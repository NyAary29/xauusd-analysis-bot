"""Signaux d'entrée : détection du déclenchement et suivi du résultat.

Un signal naît quand, pour un marché au biais au moins « modéré » :
1. le prix est revenu dans la zone du plan (sur l'une des 4 dernières bougies M15) ;
2. une confirmation apparaît : bougie M15 clôturée dans le sens du biais et
   dans/au-delà de la zone, ou BOS/CHoCH M5 dans le sens du biais ;
3. le prix n'a pas dépassé l'invalidation et le TP1 offre au moins MIN_RR.

Le résultat est suivi sur les bougies M5 : SL touché, ou TP1 atteint (le stop
passe alors au prix d'entrée), puis TP2 ou retour à l'entrée.
Gain mesuré : 50 % de la position fermée au TP1, le reste au TP2 ou à l'entrée.
"""
from datetime import datetime, timezone

MIN_RR = 1.2               # rendement minimal vers le TP1, en R
VALIDITY_MIN = 30          # durée pendant laquelle l'entrée au prix indiqué reste pertinente
COOLDOWN_MIN = 120         # pas de nouveau signal sur un marché avant ce délai après une clôture
TRACK_MAX_HOURS = 72       # un signal encore ouvert après ce délai est clôturé au prix du marché
MAX_STORED = 200

OPEN_STATES = ("actif", "tp1")
LABELS = {
    "actif": "En cours",
    "tp1": "TP1 atteint · stop à l'entrée",
    "tp2": "TP2 atteint",
    "be": "TP1 puis retour à l'entrée",
    "sl": "Stop loss touché",
    "timeout": "Clôturé après 72 h",
}


def iso(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def detect(m, now, signals):
    """Retourne (signal | None, état lisible)."""
    plan = m.get("plan", {})
    if not m.get("market_open"):
        return None, "Marché fermé"
    if "zone" not in plan or m.get("strength", 0) < 2:
        return None, "Pas de setup (biais trop faible)"

    key = m["key"]
    for s in signals:
        if s["market"] == key and s["status"] in OPEN_STATES:
            return None, f"Signal {s['side'].lower()} déjà en cours"
        closed = s.get("closed_epoch")
        if s["market"] == key and closed and now - closed < COOLDOWN_MIN * 60:
            return None, "Pause après le dernier signal"

    bull = m["direction"] > 0
    tfs = m["timeframes"]
    m15, m5 = tfs["M15"], tfs["M5"]
    zlo, zhi = plan["zone"]
    tol = 0.1 * (m15["atr14"] or 0)
    recent = m15["recent"]

    touched = (any(c["low"] <= zhi + tol for c in recent) if bull
               else any(c["high"] >= zlo - tol for c in recent))
    if not touched:
        return None, f"En attente du retour dans la zone {zlo} – {zhi}"

    last = recent[-1]
    if bull:
        candle_ok = last["close"] > last["open"] and last["close"] >= zlo
        bos_ok = m5["structure_event"] in ("BOS haussier", "CHoCH haussier")
    else:
        candle_ok = last["close"] < last["open"] and last["close"] <= zhi
        bos_ok = m5["structure_event"] in ("BOS baissier", "CHoCH baissier")
    if not (candle_ok or bos_ok):
        return None, "Prix dans la zone, en attente de confirmation M15/M5"

    price, stop = m["price"], plan["stop"]
    tp1, tp2 = plan["tp1"], plan["tp2"]
    sgn = 1 if bull else -1
    risk = sgn * (price - stop)
    if risk <= 0:
        return None, "Prix au-delà de l'invalidation : setup annulé"
    rr1 = sgn * (tp1 - price) / risk
    rr2 = sgn * (tp2 - price) / risk
    if rr1 < MIN_RR:
        return None, f"Prix trop éloigné de la zone (TP1 à {rr1:.1f} R seulement)"

    reasons = []
    if candle_ok:
        reasons.append(f"bougie M15 {'haussière' if bull else 'baissière'} clôturée dans la zone")
    if bos_ok:
        reasons.append(f"{m5['structure_event']} en M5")

    d = m["decimals"]
    signal = {
        "id": f"{key}-{now}",
        "market": key,
        "label": m["label"],
        "emoji": m.get("emoji", ""),
        "side": "ACHAT" if bull else "VENTE",
        "direction": 1 if bull else -1,
        "decimals": d,
        "pip": m.get("pip"),
        "entry": round(price, d),
        "sl": round(stop, d),
        "tp1": round(tp1, d),
        "tp2": round(tp2, d),
        "rr1": round(rr1, 1),
        "rr2": round(rr2, 1),
        "risk": round(risk, d),
        "zone": plan["zone"],
        "bias": m["bias"],
        "score": m["score"],
        "confirmation": " + ".join(reasons),
        "created_epoch": now,
        "created_at": iso(now),
        "valid_until": iso(now + VALIDITY_MIN * 60),
        "status": "actif",
        "status_label": LABELS["actif"],
        "stop_current": round(stop, d),
        "result_r": None,
        "closed_epoch": None,
        "closed_at": None,
    }
    return signal, "Signal envoyé"


def _close(s, status, epoch, result_r):
    s["status"] = status
    s["status_label"] = LABELS[status]
    s["closed_epoch"] = int(epoch)
    s["closed_at"] = iso(int(epoch))
    s["result_r"] = round(result_r, 2)


def track(s, m5_frame, now):
    """Fait avancer un signal ouvert sur les bougies M5. Retourne la liste des
    nouveaux états atteints (pour notification)."""
    events = []
    sgn = s["direction"]
    # Les bougies postérieures à celle où le signal a été émis.
    start = (s["created_epoch"] // 300 + 1) * 300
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
            if hit(s["tp1"], favorable):
                s["status"] = "tp1"
                s["status_label"] = LABELS["tp1"]
                s["stop_current"] = s["entry"]
                s["tp1_epoch"] = int(c.epoch)
                events.append("tp1")
                continue
        if s["status"] == "tp1":
            if hit(s["tp2"], favorable):
                _close(s, "tp2", c.epoch, (s["rr1"] + s["rr2"]) / 2)
                events.append("tp2")
                break
            if stopped(s["entry"], adverse):
                _close(s, "be", c.epoch, s["rr1"] / 2)
                events.append("be")
                break

    if s["status"] in OPEN_STATES and now - s["created_epoch"] > TRACK_MAX_HOURS * 3600:
        price = last_close if last_close is not None else s["entry"]
        open_r = sgn * (price - s["entry"]) / s["risk"] if s["risk"] else 0
        result = s["rr1"] / 2 + open_r / 2 if s["status"] == "tp1" else open_r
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
    }


def trim(signals):
    return signals[:MAX_STORED]
