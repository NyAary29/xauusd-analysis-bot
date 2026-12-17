"""Signaux d'entrée : détection du déclenchement et suivi du résultat.

Un signal naît quand, pour un marché au biais au moins « modéré » :
1. le prix est revenu dans la zone du plan (sur l'une des 4 dernières bougies M15) ;
2. une confirmation apparaît (config.STRATEGY["confirmation"]) ;
3. le prix n'a pas dépassé l'invalidation et le TP1 offre au moins min_rr ;
4. filtres : H4 aligné, sessions, ADX H1, pas d'annonce majeure à ±30 min.
Les règles sont dans config.STRATEGY.

Le résultat est suivi sur les bougies M5 selon la sortie choisie
(config.STRATEGY["exit"]) : SL touché, ou TP1 atteint (le stop passe alors au
prix d'entrée), puis TP2 ou retour à l'entrée.
"""
from datetime import datetime, timedelta, timezone

from . import risk as rk
from .config import ALL_MARKETS, STRATEGY, TIMEFRAMES

VALIDITY_MIN = 30          # durée pendant laquelle l'entrée au prix indiqué reste pertinente
TRACK_MAX_HOURS = 72       # un signal encore ouvert après ce délai est clôturé au prix du marché
MAX_STORED = 200

OPEN_STATES = ("actif", "tp1")
LABELS = {
    "actif": "En cours",
    "tp1": "TP1 atteint · stop à l'entrée",
    "tp1_full": "TP1 atteint · position fermée",
    "tp1_be": "TP1 atteint · stop à l'entrée",
    "tp2": "TP2 atteint",
    "be": "TP1 puis retour à l'entrée",
    "sl": "Stop loss touché",
    "timeout": "Clôturé après le délai maximal",
}


def value_per_001(key, entry, sl, tp1, tp2, usd_rates=None):
    """Gain ou perte en $ pour 0.01 lot, pour que chacun choisisse son lot.

    Montant = lot × contrat × écart, en devise de cotation, converti en $ :
    tel quel si la cotation est en USD, divisé par le prix si la base est l'USD
    (USD/JPY…), sinon avec le cours USD/devise fourni (`usd_rates`, ex. {"JPY": 155.2}).
    Retourne None si la conversion est impossible."""
    cfg = ALL_MARKETS[key]
    quote = cfg.get("quote", "USD")
    if quote == "USD":
        rate = 1.0
    elif cfg.get("base") == "USD":
        rate = entry
    else:
        rate = (usd_rates or {}).get(quote)
        if not rate:
            return None
    unit = 0.01 * cfg["contract"] / rate
    return {"sl": round(unit * abs(entry - sl), 2), "tp1": round(unit * abs(tp1 - entry), 2),
            "tp2": round(unit * abs(tp2 - entry), 2)}


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def confirmation(m, bull, zlo, zhi, mode, tf="M15"):
    """Retourne la liste des confirmations présentes (vide = pas de confirmation)."""
    recent = m["timeframes"][tf]["recent"]
    last, prev = recent[-1], recent[-2]
    rng = last["high"] - last["low"]
    reasons = []
    if mode == "candle":
        ok = (last["close"] > last["open"] and last["close"] >= zlo) if bull else \
             (last["close"] < last["open"] and last["close"] <= zhi)
        if ok:
            reasons.append(f"bougie {tf} {'haussière' if bull else 'baissière'} clôturée dans la zone")
    else:
        if bull:
            green = last["close"] > last["open"] and last["close"] >= zlo
            rejection = green and rng > 0 and (last["close"] - last["low"]) >= 0.6 * rng \
                and (last["open"] - last["low"]) >= 0.4 * (last["close"] - last["open"])
            engulf = green and prev["close"] < prev["open"] and last["close"] >= prev["open"]
        else:
            red = last["close"] < last["open"] and last["close"] <= zhi
            rejection = red and rng > 0 and (last["high"] - last["close"]) >= 0.6 * rng \
                and (last["high"] - last["open"]) >= 0.4 * (last["open"] - last["close"])
            engulf = red and prev["close"] > prev["open"] and last["close"] <= prev["open"]
        if engulf:
            reasons.append(f"bougie {tf} englobante {'haussière' if bull else 'baissière'}")
        elif rejection:
            reasons.append(f"bougie {tf} de rejet {'haussière' if bull else 'baissière'} (mèche dans la zone)")
    if mode in ("candle", "strict"):
        event = m["timeframes"]["M5"]["structure_event"]
        if event in (("BOS haussier", "CHoCH haussier") if bull else ("BOS baissier", "CHoCH baissier")):
            reasons.append(f"{event} en M5")
    return reasons


# Familles de setups : un signal ouvert ne bloque que sa propre famille.
FAMILY = {"tendance": "swing", "retournement": "swing", "range": "swing",
          "rsi": "swing", "scalp": "scalp", "cassure": "cassure"}


def _blocked(m, now, signals, p, kind="tendance", direction=0):
    """Raison commune d'interdire un nouveau signal sur ce marché, sinon None.

    Un signal ouvert bloque les signaux de la même famille, et tout signal de
    sens opposé (jamais un achat et une vente en même temps sur un marché)."""
    key = m["key"]
    fam = FAMILY.get(kind, "swing")
    for s in signals:
        if s["market"] != key:
            continue
        same = FAMILY.get(s.get("kind", "tendance"), "swing") == fam
        if s["status"] in OPEN_STATES and (same or (direction and s["direction"] != direction)):
            return f"Signal {s['side'].lower()} déjà en cours"
        closed = s.get("closed_epoch")
        if same and closed and now - closed < p["cooldown_min"] * 60:
            return "Pause après le dernier signal"
    limit = p.get("max_losses_per_day")
    if limit:
        day = now // 86400
        losses = sum(1 for s in signals if s["market"] == key and s.get("status") == "sl"
                     and s.get("closed_epoch") and s["closed_epoch"] // 86400 == day)
        if losses >= limit:
            return f"{losses} stops touchés aujourd'hui sur ce marché : pause jusqu'à demain"
    hour = datetime.fromtimestamp(now, timezone.utc).hour
    if p["sessions"] and not (p["sessions"][0] <= hour < p["sessions"][1]):
        return "Hors des sessions de Londres et New York : pas de nouveau signal"
    news = m.get("news_block")
    if news:
        when = datetime.fromtimestamp(news["epoch"], timezone.utc) + timedelta(hours=3)
        return f"Annonce {news['currency']} « {news['title']} » à {when:%H:%M} (Madagascar) : pas de nouveau signal"
    return None


def detect(m, now, signals, params=None):
    """Retourne (signal | None, état lisible). Essaie le plan principal (tendance,
    retournement ou range) puis les setups supplémentaires (cassure, scalping)."""
    p = params or STRATEGY
    if not m.get("market_open"):
        return None, "Marché fermé"
    status = _detect_main(m, now, signals, p)
    if status[0]:
        return status
    extra = []
    for plan in m.get("setups") or []:
        kind = {"breakout": "cassure"}.get(plan["kind"], plan["kind"])
        reason = _blocked(m, now, signals, p, kind, plan["direction"])
        if reason:
            extra.append(f"{kind} : {reason.lower()}")
            continue
        detector = {"cassure": _detect_breakout, "scalp": _detect_scalp, "rsi": _detect_rsi}[kind]
        s, st = detector(m, now, p, plan)
        if s:
            return s, st
        extra.append(f"{kind} : {st[0].lower()}{st[1:]}")
    return None, " · ".join([status[1]] + extra)


def _detect_main(m, now, signals, p):
    plan = m.get("plan", {})
    is_range = plan.get("kind") == "range"
    is_reversal = plan.get("kind") == "reversal"
    if not is_range and ("zone" not in plan or (not is_reversal and m.get("strength", 0) < p["min_strength"])):
        return None, "Pas de setup (ni tendance exploitable, ni range propre)"
    kind = "range" if is_range else "retournement" if is_reversal else "tendance"
    reason = _blocked(m, now, signals, p, kind, 0 if is_range else plan.get("direction", m["direction"]))
    if reason:
        return None, reason
    return _detect_range(m, now, p) if is_range else _detect_trend(m, now, p)


def _detect_scalp(m, now, p, plan):
    """Scalping : retour vers l'EMA20 M15 sur les 4 dernières bougies M5, puis rejet M5."""
    bull = plan["direction"] > 0
    m5 = m["timeframes"]["M5"]
    zlo, zhi = plan["zone"]
    tol = 0.1 * (m5["atr14"] or 0)
    recent = m5["recent"][-4:]
    touched = (any(c["low"] <= zhi + tol for c in recent) if bull
               else any(c["high"] >= zlo - tol for c in recent))
    if not touched:
        return None, f"En attente du repli vers {zlo} – {zhi}"
    reasons = confirmation(m, bull, zlo, zhi, "strict_m15", tf="M5")
    if not reasons:
        return None, "Prix dans la zone, en attente d'une bougie de rejet M5"
    return _make_signal(m, now, p, bull, plan["stop"], plan["tp1"], plan["tp2"], plan["zone"],
                        reasons + ["tendance M15"], p["scalp_min_rr"], "scalp",
                        max_hours=p["scalp_max_hours"])


def _detect_breakout(m, now, p, plan):
    """Cassure : signal dans l'heure qui suit la clôture H1 de cassure, si le prix
    n'est pas revenu sous le niveau cassé."""
    bull = plan["direction"] > 0
    if now - (plan["candle_epoch"] + 3600) > 3600:
        return None, "Cassure trop ancienne"
    if (m["price"] - plan["level"]) * plan["direction"] <= 0:
        return None, "Prix revenu sous le niveau cassé"
    return _make_signal(m, now, p, bull, plan["stop"], plan["tp1"], plan["tp2"], plan["zone"],
                        [plan["trigger"]], p["breakout_min_rr"], "cassure")


def _detect_rsi(m, now, p, plan):
    """RSI : signal dans les 30 minutes qui suivent la clôture de la bougie de sortie de zone."""
    seconds = TIMEFRAMES[p["rsi_tf"]][0]
    if now - (plan["candle_epoch"] + seconds) > VALIDITY_MIN * 60:
        return None, "Sortie de zone RSI trop ancienne"
    return _make_signal(m, now, p, plan["direction"] > 0, plan["stop"], plan["tp1"], plan["tp2"],
                        plan["zone"], [plan["trigger"]], p["rsi_min_rr"], "rsi",
                        max_hours=p.get("max_hours", TRACK_MAX_HOURS))


def _detect_trend(m, now, p):
    plan = m["plan"]
    reversal = plan.get("kind") == "reversal"
    if p.get("require_h4") and not reversal:
        h4 = m["timeframes"]["H4"]["score"]
        if h4 * m["direction"] < 15:
            return None, f"H4 pas aligné avec le biais (score {h4:+d}) : pas d'entrée"
    adx_h1 = m["timeframes"]["H1"].get("adx14") or 0
    if adx_h1 < p["min_adx_h1"]:
        return None, f"ADX H1 à {adx_h1:.0f} : tendance trop faible pour entrer"

    bull = plan.get("direction", m["direction"]) > 0
    m15 = m["timeframes"]["M15"]
    zlo, zhi = plan["zone"]
    tol = 0.1 * (m15["atr14"] or 0)
    recent = m15["recent"][-p["zone_lookback"]:]

    touched = (any(c["low"] <= zhi + tol for c in recent) if bull
               else any(c["high"] >= zlo - tol for c in recent))
    if not touched:
        return None, f"En attente du retour dans la zone {zlo} – {zhi}"

    # En tendance forte, les replis sont courts : confirmation éventuellement plus souple.
    mode = p.get("confirmation_strong") if m.get("strength", 0) >= 3 and p.get("confirmation_strong") \
        else p["confirmation"]
    reasons = confirmation(m, bull, zlo, zhi, mode)
    if not reasons:
        return None, "Prix dans la zone, en attente de confirmation M15/M5"
    return _make_signal(m, now, p, bull, plan["stop"], plan["tp1"], plan["tp2"], plan["zone"],
                        reasons, p["min_rr"], "retournement" if reversal else "tendance",
                        max_hours=p.get("max_hours", TRACK_MAX_HOURS))


def _detect_range(m, now, p):
    """Range : vente sur rejet en haut du range, achat sur rejet en bas."""
    plan = m["plan"]
    m15 = m["timeframes"]["M15"]
    tol = 0.1 * (m15["atr14"] or 0)
    recent = m15["recent"][-p["zone_lookback"]:]
    lo, hi = plan["range"]
    atr = m["timeframes"]["H1"]["atr14"] or 0
    sides = []
    if any(c["high"] >= plan["sell_zone"][0] - tol for c in recent):
        sides.append((False, plan["sell_zone"]))
    if any(c["low"] <= plan["buy_zone"][1] + tol for c in recent):
        sides.append((True, plan["buy_zone"]))
    if not sides:
        return None, f"Range {plan['range'][0]} – {plan['range'][1]} : en attente d'un bord"
    for bull, zone in sides:
        reasons = confirmation(m, bull, zone[0], zone[1], p["confirmation"])
        if not reasons:
            continue
        price = m["price"]
        if bull:
            stop = min(lo - 0.3 * atr, price - p["sl_atr_min"] * atr)
            tp2 = plan["sell_zone"][0]
        else:
            stop = max(hi + 0.3 * atr, price + p["sl_atr_min"] * atr)
            tp2 = plan["buy_zone"][1]
        return _make_signal(m, now, p, bull, stop, plan["mid"], tp2, list(zone),
                            reasons + [f"rejet du {'bas' if bull else 'haut'} du range"],
                            p["range_min_rr"], "range")
    return None, "Prix au bord du range, en attente d'une bougie de rejet M15"


def _news_warning(e, now):
    if not e:
        return None
    when = datetime.fromtimestamp(e["epoch"], timezone.utc) + timedelta(hours=3)
    mins = round((e["epoch"] - now) / 60)
    rel = f"dans {mins} min" if mins > 0 else f"il y a {-mins} min"
    return (f"Annonce {e['currency']} « {e['title']} » à {when:%H:%M} ({rel}) : "
            "forte volatilité possible, spread élargi.")


def _make_signal(m, now, p, bull, stop, tp1, tp2, zone, reasons, min_rr, kind, max_hours=TRACK_MAX_HOURS):
    key = m["key"]
    price = m["price"]
    sgn = 1 if bull else -1
    risk = sgn * (price - stop)
    if risk <= 0:
        return None, "Prix au-delà de l'invalidation : setup annulé"
    atr_h1 = m["timeframes"]["H1"].get("atr14") or 0
    if p.get("max_sl_atr") and atr_h1 and risk > p["max_sl_atr"] * atr_h1:
        return None, (f"Stop trop large ({risk / atr_h1:.1f} ATR H1, max {p['max_sl_atr']}) : "
                      "signal ignoré")
    rr1 = sgn * (tp1 - price) / risk
    rr2 = sgn * (tp2 - price) / risk
    if rr1 < min_rr:
        return None, f"Prix trop éloigné de la zone (TP1 à {rr1:.1f} R seulement)"
    # Prix au-delà duquel le TP1 ne rapporte plus min_rr : protège d'une
    # notification reçue en retard (ne pas entrer si le prix a dépassé ce seuil).
    max_entry = (tp1 + min_rr * stop) / (1 + min_rr)
    if rr2 <= rr1:
        tp2, rr2 = tp1, rr1

    d = m["decimals"]
    signal = {
        "id": f"{key}-{now}",
        "market": key,
        "label": m["label"],
        "emoji": m.get("emoji", ""),
        "kind": kind,
        "side": "ACHAT" if bull else "VENTE",
        "direction": sgn,
        "decimals": d,
        "pip": m.get("pip"),
        # Type d'ordre MT5 : "market" (exécution immédiate), "limit" ou "stop"
        # (ordre en attente au prix `entry`, expiré à `valid_until`).
        "order_type": "market",
        "entry": round(price, d),
        "max_entry": round(max_entry, d),
        "sl": round(stop, d),
        "tp1": round(tp1, d),
        "tp2": round(tp2, d),
        "rr1": round(rr1, 1),
        "rr2": round(rr2, 1),
        "risk": round(risk, d),
        "zone": [round(zone[0], d), round(zone[1], d)],
        "bias": {"tendance": m["bias"], "range": "Range (pas de tendance)",
                 "retournement": "Retournement (CHoCH H1, H4 pas encore aligné)",
                 "scalp": "Scalping (tendance M15)",
                 "rsi": f"RSI · {m['bias']}",
                 "cassure": f"Cassure H1 · {m['bias']}"}[kind],
        "max_hours": max_hours,
        "score": m["score"],
        "confirmation": " + ".join(reasons),
        "created_epoch": now,
        "created_at": iso(now),
        "valid_until": iso(now + VALIDITY_MIN * 60),
        "status": "actif",
        "status_label": LABELS["actif"],
        "stop_current": round(stop, d),
        "per_001": value_per_001(key, price, stop, tp1, tp2, m.get("usd_rates")),
        "risk_check": _risk_check(key, price, stop, tp1, tp2, p.get("exit", "partial"), m.get("usd_rates")),
        "exit": p.get("exit", "partial"),
        "news_warning": _news_warning(m.get("news_near"), now),
        "result_r": None,
        "closed_epoch": None,
        "closed_at": None,
    }
    return signal, "Signal envoyé"


def _risk_check(key, entry, sl, tp1, tp2, exit_mode, usd_rates):
    """Risque réel au plus petit lot pour le compte de référence (config.ACCOUNT).
    N'influence pas la détection : le signal est émis pareil, avec la mention
    HORS BUDGET si le risque dépasse la limite du compte."""
    try:
        return rk.position(key, entry, sl, tp1, tp2, exit_mode, usd_rates=usd_rates)
    except (ValueError, KeyError, ZeroDivisionError):
        return None


def _close(s, status, epoch, result_r):
    s["status"] = status
    s["status_label"] = LABELS[status]
    s["closed_epoch"] = int(epoch)
    s["closed_at"] = iso(int(epoch))
    s["result_r"] = round(result_r, 2)
    pip = s.get("pip")
    if pip and s.get("risk"):
        s["result_pips"] = round(result_r * s["risk"] / pip, 1)


def track(s, m5_frame, now):
    """Fait avancer un signal ouvert sur les bougies M5. Retourne la liste des
    nouveaux états atteints (pour notification)."""
    events = []
    sgn = s["direction"]
    # Les bougies postérieures à celle où le signal a été émis.
    start = (s["created_epoch"] // 300 + 1) * 300
    # TP1 déjà atteint lors d'un passage précédent : seules les bougies qui suivent
    # comptent (sinon un retour à l'entrée antérieur au TP1 clôturerait le trade à tort).
    if s["status"] == "tp1" and s.get("tp1_epoch"):
        start = max(start, int(s["tp1_epoch"]) + 1)
    candles = m5_frame[m5_frame["epoch"] >= start]
    last_close = None
    for c in candles.itertuples():
        last_close = float(c.close)
        favorable = float(c.high) if sgn > 0 else float(c.low)
        adverse = float(c.low) if sgn > 0 else float(c.high)
        hit = lambda level, price: sgn * (price - level) >= 0          # niveau favorable atteint
        stopped = lambda level, price: sgn * (price - level) <= 0      # niveau adverse touché

        if s["status"] == "actif":
            # Si SL et TP1 tombent dans la même bougie M5, on retient le SL (prudence).
            if stopped(s["sl"], adverse):
                _close(s, "sl", c.epoch, -1.0)
                events.append(s["status"])
                break
            exit_mode = s.get("exit", "partial")
            if hit(s["tp1"], favorable) and exit_mode == "tp1":
                _close(s, "tp1_full", c.epoch, s["rr1"])
                events.append("tp1_full")
                break
            if hit(s["tp1"], favorable):
                s["status"] = "tp1"
                s["status_label"] = LABELS["tp1"]
                s["stop_current"] = s["entry"]
                s["tp1_epoch"] = int(c.epoch)
                events.append("tp1" if exit_mode == "partial" else "tp1_be")
                continue
        if s["status"] == "tp1":
            # partial : 50 % fermés au TP1 ; tp2 : toute la position vise le TP2.
            part = 0.5 if s.get("exit", "partial") == "partial" else 0.0
            if hit(s["tp2"], favorable):
                _close(s, "tp2", c.epoch, part * s["rr1"] + (1 - part) * s["rr2"])
                events.append("tp2")
                break
            if stopped(s["entry"], adverse):
                _close(s, "be", c.epoch, part * s["rr1"])
                events.append("be")
                break

    if s["status"] in OPEN_STATES and now - s["created_epoch"] > s.get("max_hours", TRACK_MAX_HOURS) * 3600:
        price = last_close if last_close is not None else s["entry"]
        open_r = sgn * (price - s["entry"]) / s["risk"] if s["risk"] else 0
        part = 0.5 if s.get("exit", "partial") == "partial" else 0.0
        result = part * s["rr1"] + (1 - part) * max(open_r, 0) if s["status"] == "tp1" else open_r
        _close(s, "timeout", now, result)
        events.append("timeout")
    return events


def stats(signals):
    closed = [s for s in signals if s["result_r"] is not None]
    wins = [s for s in closed if s["result_r"] > 0]
    return {
        "total": len(signals),
        "open": sum(1 for s in signals if s["status"] in OPEN_STATES),
        "closed": len(closed),
        "win_rate": round(100 * len(wins) / len(closed)) if closed else None,
        "total_r": round(sum(s["result_r"] for s in closed), 2) if closed else 0,
        "by_market": {
            key: round(sum(s["result_r"] for s in closed if s["market"] == key), 2)
            for key in sorted({s["market"] for s in closed})
        },
    }


def trim(signals):
    return signals[:MAX_STORED]
