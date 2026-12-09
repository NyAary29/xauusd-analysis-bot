"""Trois moteurs de setups ICT / SMC indépendants, un score sur 100 et le calcul du risque.

    evaluate(key, frames, now) -> {"setups": [...], "status": {moteur: raison}, "context": {...}}

`frames` : une DataFrame par unité de temps (D1, H4, H1, M15, M5). Les bougies
non clôturées à l'instant `now` sont retirées ici : aucune confirmation ne
repose sur une bougie en cours. La même fonction sert en direct et au backtest.

Conditions obligatoires (le score ne les remplace jamais) :

A. Trend Following
   1. Tendance de structure H1 définie (dernière cassure) ; H4 pas opposé.
   2. Achat en discount / vente en premium du range H1 (`require_discount`).
   3. Zone M15 dans le sens de la tendance (Order Block, Breaker, FVG ou IFVG
      non invalidé, de moins de 24 h), retestée pour la première fois sur les
      3 dernières M15.
   4. Confirmation M5 dans la zone (englobante, pin bar, rejet ou CHoCH/BOS M5).

B. Liquidity Reversal (valable contre la tendance D1)
   1. Sweep d'une liquidité (PDH/PDL, session précédente, sommet/creux M15 ou H1,
      equal highs/lows) dans les 4 dernières heures.
   2. Displacement puis CHoCH M15 dans le sens du rejet, au plus 3 h après.
   3. Retest du FVG (à défaut de l'OB) laissé par le displacement, sans clôture
      au-delà de l'extrême du sweep.
   4. Confirmation M5. Stop au-delà de l'extrême du sweep.

C. Breakout / Retest
   1. Clôture M15 au-delà d'un niveau majeur (sommet/creux H1 des 48 dernières
      heures, PDH/PDL, session précédente) avec un corps >= 0.8 ATR M15, dans
      les 4 dernières heures ; H4 pas opposé.
   2. Premier retour sur le niveau (à 0.25 ATR M15 près) dans les 3 dernières
      M15, sans clôture franche de l'autre côté.
   3. Confirmation M5.

Rejets communs : stop plus serré que 0.5 ATR M15 ou 3 spreads (bruit), plus
large que 2 ATR H1, prix déjà parti de la zone, liquidité H1/journalière opposée
à moins de 1 R, TP1 sous 1.5 R, score sous le seuil de la session.
"""
import numpy as np

from . import risk as rk
from . import smc
from .config import SMC, SPREAD, TIMEFRAMES

WINDOWS = {"D1": 60, "H4": 200, "H1": 300, "M15": 400, "M5": 300}
ENGINE_LABELS = {"trend": "Trend Following", "reversal": "Liquidity Reversal",
                 "breakout": "Breakout / Retest"}
SESSION_POINTS = {"overlap": 10, "london": 9, "newyork": 8, "asia": 3, "off": 0}
SCORE_MAX = {"structure": 20, "liquidity": 15, "displacement": 10, "order_block": 10, "fvg": 10,
             "premium_discount": 10, "price_action": 10, "mtf": 5, "session": 10}


# --------------------------------------------------------------------------
# Contexte multi-unités de temps
# --------------------------------------------------------------------------

def closed(df, seconds, now):
    """Bougies clôturées à l'instant `now` uniquement."""
    return df[df["epoch"].to_numpy() + seconds <= now]


class TF:
    """Analyse SMC d'une unité de temps."""

    def __init__(self, df, left, right, p, full=False):
        self.df = df.reset_index(drop=True)
        self.o, self.h, self.l, self.c, self.ep = smc.arrays(self.df)
        self.n = len(self.c)
        self.atr = smc.atr_array(self.df)
        self.atr_last = float(self.atr[-1]) if self.n and not np.isnan(self.atr[-1]) else 0.0
        self.st = smc.structure(self.df, left, right, p["disp_atr"], self.atr)
        self.trend = self.st["trend"]
        self.range = smc.dealing_range(self.df, self.st)
        self.pools = smc.liquidity_pools(self.df, self.st["swings"], self.atr_last, p["eq_tol_atr"])
        if full:
            self.obs = smc.order_blocks(self.df, self.st["events"])
            self.fvgs = smc.fair_value_gaps(self.df, self.atr, p["fvg_min_gap_atr"],
                                            lookback=p["poi_max_age"] + 3)

    def track(self, d, top, bottom, created):
        """Première bougie revenue dans la zone après `created`, et première clôture au-delà."""
        after = slice(created + 1, self.n)
        if d > 0:
            touched = smc._first(self.l[after] <= top)
            invalid = smc._first(self.c[after] < bottom)
        else:
            touched = smc._first(self.h[after] >= bottom)
            invalid = smc._first(self.c[after] > top)
        shift = created + 1
        return (None if touched is None else touched + shift,
                None if invalid is None else invalid + shift)


def build_context(key, frames, now, p=None, cache=None):
    p = {**SMC, **(p or {})}
    cache = cache if cache is not None else {}
    tfs = {}
    for tf in ("D1", "H4", "H1", "M15", "M5"):
        seconds = TIMEFRAMES[tf][0]
        df = closed(frames[tf], seconds, now).tail(WINDOWS[tf])
        if len(df) < 30:
            raise RuntimeError(f"{tf} : historique insuffisant")
        last = int(df["epoch"].iloc[-1])
        ck = (key, tf, last)
        if ck not in cache:
            if tf in ("D1", "H4", "H1"):
                cache[ck] = TF(df, p["htf_swing"], p["htf_swing"], p)
            else:
                cache[ck] = TF(df, p["swing_left"], p["swing_right"], p, full=(tf == "M15"))
            if len(cache) > 400:
                for old in list(cache)[:200]:
                    cache.pop(old)
        tfs[tf] = cache[ck]
    d1 = tfs["D1"]
    ctx = {
        "key": key, "now": now, "p": p, "tf": tfs,
        "price": float(tfs["M5"].c[-1]),
        "spread": SPREAD.get(key, 0.0),
        "session": smc.session_name(now),
        "pdh": float(d1.h[-1]), "pdl": float(d1.l[-1]),
        "prev_sessions": smc.previous_sessions(tfs["M15"].df.tail(160)),
    }
    return ctx


def _m15_index(m15, epoch):
    """Indice de la première bougie M15 qui ouvre à `epoch` ou après."""
    return int(np.searchsorted(m15.ep, epoch, side="left"))


def external_levels(ctx, d):
    """Niveaux de liquidité extérieurs, côté `d` (+1 : au-dessus = BSL ; -1 : en dessous = SSL).
    Retour [(prix, libellé, disponible_à_partir_de_l_indice_M15)]."""
    m15, h1 = ctx["tf"]["M15"], ctx["tf"]["H1"]
    out = []
    day_start = _m15_index(m15, int(ctx["tf"]["D1"].ep[-1]) + 86400)
    out.append((ctx["pdh"] if d > 0 else ctx["pdl"], "PDH" if d > 0 else "PDL", day_start))
    for name, s in ctx["prev_sessions"].items():
        lab = {"asia": "Asie", "london": "Londres", "newyork": "New York"}[name]
        off = len(m15.df) - min(160, len(m15.df))
        out.append((s["high"] if d > 0 else s["low"], f"{'plus haut' if d > 0 else 'plus bas'} session {lab}",
                    off + s["end_idx"] + 1))
    kind = "H" if d > 0 else "L"
    for sw in h1.st["swings"]:
        if sw["kind"] == kind and sw["idx"] >= h1.n - 48:
            out.append((sw["price"], f"{'sommet' if d > 0 else 'creux'} H1",
                        _m15_index(m15, int(h1.ep[sw["confirmed"]]) + 3600)))
    for sw in m15.st["swings"]:
        if sw["kind"] == kind and sw["idx"] >= m15.n - 96:
            out.append((sw["price"], f"{'sommet' if d > 0 else 'creux'} M15", sw["confirmed"] + 1))
    return out


# --------------------------------------------------------------------------
# Confirmation M5
# --------------------------------------------------------------------------

def m5_confirmation(ctx, d, top, bottom):
    """Confirmation M5 dans la zone [bottom, top] : retour en zone sur les 6 dernières
    M5, puis motif de price action ou CHoCH/BOS M5 sur les `m5_bars` dernières.

    Retour {label, extreme} ou None. `extreme` : plus bas (achat) / plus haut
    (vente) atteint en M5 depuis le retour en zone, pour placer le stop."""
    m5, p = ctx["tf"]["M5"], ctx["p"]
    tol = 0.1 * ctx["tf"]["M15"].atr_last
    n = m5.n
    w0 = max(1, n - 6)
    inside = (m5.l[w0:] <= top + tol) if d > 0 else (m5.h[w0:] >= bottom - tol)
    z = smc._first(inside)
    if z is None:
        return None
    z += w0
    if d * (m5.c[-1] - (bottom if d > 0 else top)) <= 0:
        return None                          # dernière M5 clôturée de l'autre côté de la zone
    label = None
    for j in range(n - 1, max(z, n - p["m5_bars"]) - 1, -1):
        pat = smc.pattern(m5.o, m5.h, m5.l, m5.c, j, d)
        if pat:
            label = f"{pat} {'haussière' if d > 0 else 'baissière'} M5"
            break
    if label is None:
        ev = next((e for e in reversed(m5.st["events"]) if e["idx"] >= max(z, n - p["m5_bars"])
                   and e["dir"] == d), None)
        if ev:
            label = f"{ev['type']} {'haussier' if d > 0 else 'baissier'} M5"
    if label is None:
        return None
    extreme = float(m5.l[z:].min()) if d > 0 else float(m5.h[z:].max())
    return {"label": label, "extreme": extreme}


# --------------------------------------------------------------------------
# Finalisation commune : stop, objectifs, score, risque
# --------------------------------------------------------------------------

def _targets(ctx, d, entry, risk):
    """TP1 / TP2 sur la liquidité opposée ; refus si une liquidité H1/journalière est trop proche."""
    p = ctx["p"]
    levels = []
    for price, label, _ in external_levels(ctx, d):
        levels.append((price, label))
    for pool in ctx["tf"]["M15"].pools["BSL" if d > 0 else "SSL"]:
        levels.append((pool["price"], f"{pool['label']} M15"))
    rs = sorted({(round(d * (price - entry) / risk, 3), label) for price, label in levels if d * (price - entry) > 0})
    for r, label in rs:
        major = "H1" in label or label in ("PDH", "PDL")
        if major and r < p["min_room_r"]:
            return None, f"{label} à {r:.1f} R seulement : pas assez de place jusqu'à la liquidité opposée"
    tp1 = next(((r, lab) for r, lab in rs if p["min_rr"] <= r <= p["max_tp1_rr"]), None)
    if tp1 is None:
        tp1 = (p["tp1_default_rr"], f"{p['tp1_default_rr']} R")
    tp2 = next(((r, lab) for r, lab in rs if tp1[0] + 0.5 <= r <= 6), None)
    if tp2 is None:
        r2 = max(p["tp2_rr"], tp1[0] + 1)
        tp2 = (r2, f"{r2:g} R")
    return (entry + d * tp1[0] * risk, tp1[1], tp1[0], entry + d * tp2[0] * risk, tp2[1], tp2[0]), None


def _score(ctx, d, parts):
    """Score sur 100 : chaque composante plafonnée à SCORE_MAX."""
    tf = ctx["tf"]
    s = {}
    s["structure"] = (10 if tf["H1"].trend == d else 0) + (5 if tf["H4"].trend == d else 2 if tf["H4"].trend == 0 else 0) \
        + (5 if any(e["dir"] == d and e["idx"] >= tf["M15"].n - 24 for e in tf["M15"].st["events"]) else 0)
    s["liquidity"] = 15 if parts.get("sweep") else 7 if parts.get("liquidity_target") else 0
    s["displacement"] = 10 if parts.get("displacement") else 0
    s["order_block"] = 10 if parts.get("order_block") else 0
    s["fvg"] = 10 if parts.get("fvg") else 0
    pos = smc.zone_position(ctx["entry"], tf["H1"].range)
    if pos is None:
        s["premium_discount"] = 0
    else:
        q = pos if d > 0 else 1 - pos
        s["premium_discount"] = 10 if q < 0.5 else 4 if q < 0.62 else 0
    pa = parts.get("price_action", "")
    s["price_action"] = 10 if ("englobante" in pa or "CHoCH" in pa) else 8 if pa else 0
    s["mtf"] = 5 if tf["D1"].trend == d else 2 if tf["D1"].trend == 0 else 0
    s["session"] = SESSION_POINTS[ctx["session"]]
    s = {k: min(v, SCORE_MAX[k]) for k, v in s.items()}
    return sum(s.values()), s


def finalize(ctx, engine, d, zone, invalidation, confirmations, parts, justification):
    """Transforme un setup validé en signal complet, ou retourne (None, raison)."""
    p = ctx["p"]
    m15, h1 = ctx["tf"]["M15"], ctx["tf"]["H1"]
    entry = ctx["price"]
    ctx["entry"] = entry
    buffer = p["sl_buffer_atr"] * m15.atr_last
    sl = invalidation - d * buffer
    risk = d * (entry - sl)
    if risk <= 0:
        return None, "Prix au-delà de l'invalidation"
    edge = zone[1] if d > 0 else zone[0]
    if d * (entry - edge) > p["max_chase_atr_m15"] * m15.atr_last:
        return None, "Prix déjà reparti loin de la zone : entrée tardive refusée"
    min_risk = max(p["min_sl_atr_m15"] * m15.atr_last, p["min_sl_spreads"] * ctx["spread"])
    if risk < min_risk:
        return None, "Stop structurel trop serré (dans le bruit du marché) : setup rejeté"
    if h1.atr_last and risk > p["max_sl_atr_h1"] * h1.atr_last:
        return None, f"Stop structurel trop large ({risk / h1.atr_last:.1f} ATR H1) : setup rejeté"
    tg, why = _targets(ctx, d, entry, risk)
    if tg is None:
        return None, why
    tp1, tp1_label, rr1, tp2, tp2_label, rr2 = tg
    parts["liquidity_target"] = "R" not in tp1_label
    score, breakdown = _score(ctx, d, parts)
    need = p["min_score"][ctx["session"]]
    if score < need:
        return None, f"Score {score}/100 sous le seuil de la session ({need})"
    pos = rk.position(ctx["key"], entry, sl, tp1, tp2, p["exit"])
    side = "BUY" if d > 0 else "SELL"
    return {
        "market": ctx["key"], "engine": engine, "type": ENGINE_LABELS[engine],
        "side": side, "direction": d, "timeframes": "M15 / M5",
        "entry": entry, "sl": sl, "tp1": tp1, "tp2": tp2,
        "tp1_target": tp1_label, "tp2_target": tp2_label,
        "rr1": round(rr1, 2), "rr2": round(rr2, 2), "risk_distance": risk,
        "max_entry": entry + d * 0.25 * risk,   # au-delà, le TP1 perd trop de R : ne pas entrer
        "zone": [float(zone[0]), float(zone[1])],
        "score": score, "score_detail": breakdown, "min_score": need,
        "session": ctx["session"], "session_label": smc.SESSION_LABELS[ctx["session"]],
        "confirmations": confirmations, "justification": justification,
        "invalidation": (f"Clôture M15 {'sous' if d > 0 else 'au-dessus de'} {sl:.5g} "
                         f"(au-delà de l'invalidation structurelle {invalidation:.5g})"),
        "position": pos, "tradable": pos["tradable"], "exit": p["exit"], "max_hours": p["max_hours"],
        "created_epoch": ctx["now"],
    }, None


# --------------------------------------------------------------------------
# A. Trend Following
# --------------------------------------------------------------------------

def _pois(m15, d, p):
    """Zones M15 dans le sens `d` : OB, Breakers, FVG, IFVG non invalidés et récents."""
    n = m15.n
    out = []
    for ob in m15.obs:
        if ob["dir"] == d and ob["created"] >= n - p["poi_max_age"] and ob["invalid"] is None:
            out.append(("Order Block", ob["bottom"], ob["top"], ob["created"], ob["touched"], ob["displacement"]))
        if ob["dir"] == -d and ob["invalid"] is not None and ob["invalid"] >= n - p["poi_max_age"]:
            t, inv = m15.track(d, ob["top"], ob["bottom"], ob["invalid"])
            if inv is None:
                out.append(("Breaker Block", ob["bottom"], ob["top"], ob["invalid"], t, ob["displacement"]))
    for f in m15.fvgs:
        if f["dir"] == d and f["created"] >= n - p["poi_max_age"] and f["invalid"] is None:
            out.append(("FVG", f["bottom"], f["top"], f["created"], f["touched"], f["displacement"]))
        if f["dir"] == -d and f["invalid"] is not None and f["invalid"] >= n - p["poi_max_age"]:
            t, inv = m15.track(d, f["top"], f["bottom"], f["invalid"])
            if inv is None:
                out.append(("IFVG", f["bottom"], f["top"], f["invalid"], t, False))
    return out


def trend_following(ctx):
    p, tf = ctx["p"], ctx["tf"]
    m15 = tf["M15"]
    d = tf["H1"].trend
    if d == 0:
        return None, "Pas de tendance de structure H1"
    if tf["H4"].trend == -d:
        return None, "H4 opposé à la tendance H1"
    word = "haussière" if d > 0 else "baissière"
    pos = smc.zone_position(ctx["price"], tf["H1"].range)
    if p["require_discount"] and pos is not None and (pos >= 0.5 if d > 0 else pos <= 0.5):
        return None, f"Tendance H1 {word}, mais prix en {'premium' if d > 0 else 'discount'} ({pos:.0%} du range H1)"
    n = m15.n
    fresh = [z for z in _pois(m15, d, p) if z[4] is not None and z[4] >= n - p["retest_bars"]]
    if not fresh:
        return None, f"Tendance H1 {word} : en attente d'un retour sur un OB / FVG M15"
    fresh.sort(key=lambda z: z[3], reverse=True)
    reason = None
    for name, bottom, top, created, touched, disp in fresh:
        conf = m5_confirmation(ctx, d, top, bottom)
        if not conf:
            reason = f"Retour sur {name} M15, en attente de confirmation M5"
            continue
        inv = min(bottom, conf["extreme"]) if d > 0 else max(top, conf["extreme"])
        overl = lambda kind: any(f["dir"] == d and f["invalid"] is None and f["bottom"] <= top and f["top"] >= bottom
                                 for f in (m15.fvgs if kind == "fvg" else m15.obs))
        parts = {"order_block": name in ("Order Block", "Breaker Block") or overl("ob"),
                 "fvg": name in ("FVG", "IFVG") or overl("fvg"),
                 "displacement": disp, "price_action": conf["label"]}
        confirmations = [f"Tendance H1 {word} ({tf['H1'].st['events'][-1]['type']})",
                         f"H4 {'aligné' if tf['H4'].trend == d else 'neutre'}",
                         f"{name} M15 {bottom:.5g} – {top:.5g} retesté",
                         f"{'Discount' if d > 0 else 'Premium'} H1 ({pos:.0%} du range)" if pos is not None else "Range H1 indéfini",
                         conf["label"]]
        if disp:
            confirmations.insert(3, "Displacement à l'origine de la zone")
        just = (f"Tendance de structure H1 {word}. Le prix corrige vers le "
                f"{'discount' if d > 0 else 'premium'} du range H1 et revient pour la première fois "
                f"sur un {name} M15 ({bottom:.5g} – {top:.5g}). Confirmation M5 : {conf['label']}. "
                f"Continuation attendue vers la liquidité {'au-dessus' if d > 0 else 'en dessous'}.")
        s, why = finalize(ctx, "trend", d, (bottom, top), inv, confirmations, parts, just)
        if s:
            return s, None
        reason = why
    return None, reason


# --------------------------------------------------------------------------
# B. Liquidity Reversal
# --------------------------------------------------------------------------

def liquidity_reversal(ctx):
    p, tf = ctx["p"], ctx["tf"]
    m15 = tf["M15"]
    n = m15.n
    best_reason = "Pas de prise de liquidité récente"
    for d in (1, -1):
        word = "haussier" if d > 0 else "baissier"
        side = "SSL" if d > 0 else "BSL"
        sweeps = []
        for price, label, avail in external_levels(ctx, -d):
            s = smc.find_sweep(m15.df, price, avail, d)
            if s is not None and s >= n - p["sweep_max_age"]:
                sweeps.append((s, price, label))
        for s, level, label in sorted(sweeps, reverse=True):
            # L'extrême du sweep doit tenir : un nouveau plus bas (haut) ensuite l'annule.
            extreme = float(m15.l[s]) if d > 0 else float(m15.h[s])
            later = m15.l[s + 1:] if d > 0 else m15.h[s + 1:]
            if later.size and d * (later - extreme).min() < 0:
                best_reason = f"Sweep {side} ({label}) dépassé ensuite : prise de liquidité annulée"
                continue
            ev = next((e for e in m15.st["events"] if e["dir"] == d and e["type"] == "CHoCH"
                       and s < e["idx"] <= s + p["choch_max_after_sweep"]), None)
            if ev is None:
                best_reason = f"Sweep {side} ({label}) : en attente d'un CHoCH M15 {word}"
                continue
            disp = any(smc.displacement(m15.o, m15.h, m15.l, m15.c, m15.atr, j, d, p["disp_atr"])
                       for j in range(s, ev["idx"] + 1))
            if not disp:
                best_reason = f"Sweep {side} et CHoCH M15, mais sans displacement"
                continue
            zone = None
            fv = [f for f in m15.fvgs if f["dir"] == d and s < f["created"] <= ev["idx"] + 2 and f["invalid"] is None]
            if fv:
                f = fv[-1]
                zone = ("FVG", f["bottom"], f["top"], f["touched"])
            else:
                ob = next((o for o in m15.obs if o["created"] == ev["idx"] and o["dir"] == d and o["invalid"] is None), None)
                if ob:
                    zone = ("Order Block", ob["bottom"], ob["top"], ob["touched"])
            if zone is None:
                best_reason = "Sweep, displacement et CHoCH : pas de zone d'entrée exploitable"
                continue
            name, bottom, top, touched = zone
            if touched is None or touched < n - p["retest_bars"] or touched <= ev["idx"]:
                best_reason = f"{'MSS' if ev['mss'] else 'CHoCH'} {word} après sweep {side} : en attente du retest du {name}"
                continue
            conf = m5_confirmation(ctx, d, top, bottom)
            if not conf:
                best_reason = f"Retest du {name} après sweep, en attente de confirmation M5"
                continue
            inv = min(extreme, conf["extreme"]) if d > 0 else max(extreme, conf["extreme"])
            parts = {"sweep": True, "displacement": True, "order_block": name == "Order Block" or any(
                o["dir"] == d and o["created"] == ev["idx"] for o in m15.obs), "fvg": name == "FVG",
                "price_action": conf["label"]}
            confirmations = [f"{'Sell' if d > 0 else 'Buy'} Side Liquidity sweep ({label} {level:.5g})",
                             f"Displacement {word}", f"{'MSS' if ev['mss'] else 'CHoCH'} M15 {word}",
                             f"Retest du {name} M15 {bottom:.5g} – {top:.5g}", conf["label"]]
            just = (f"Le prix a pris la liquidité {side} ({label} à {level:.5g}) puis a été rejeté. "
                    f"Un displacement {word} a cassé la structure M15 ({ev['type']}), laissant un {name} "
                    f"que le prix vient retester. Confirmation M5 : {conf['label']}. Invalidation au-delà "
                    f"de l'extrême du sweep ({extreme:.5g}).")
            sig, why = finalize(ctx, "reversal", d, (bottom, top), inv, confirmations, parts, just)
            if sig:
                return sig, None
            best_reason = why
    return None, best_reason


# --------------------------------------------------------------------------
# C. Breakout / Retest
# --------------------------------------------------------------------------

def breakout_retest(ctx):
    p, tf = ctx["p"], ctx["tf"]
    m15 = tf["M15"]
    n, atr = m15.n, m15.atr_last
    tol = p["retest_tol_atr"] * atr
    best_reason = "Pas de cassure récente d'un niveau majeur"
    for d in (1, -1):
        if tf["H4"].trend == -d:
            continue
        word = "haussière" if d > 0 else "baissière"
        for level, label, avail in external_levels(ctx, d):
            if "M15" in label:
                continue
            seg = slice(max(0, avail), n)
            beyond = d * (m15.c[seg] - level) > 0
            b = smc._first(beyond)
            if b is None:
                continue
            b += seg.start
            if b < n - p["breakout_max_age"]:
                continue
            body = d * (m15.c[b] - m15.o[b])
            rng = m15.h[b] - m15.l[b]
            if body < p["breakout_min_body_atr"] * atr or body < 0.5 * rng:
                best_reason = f"Cassure {word} de {label} sans bougie d'impulsion"
                continue
            after = slice(b + 1, n)
            if after.start >= n:
                best_reason = f"Cassure {word} de {label} : en attente du retest"
                continue
            if (d * (m15.c[after] - level) < -tol).any():
                best_reason = f"Cassure {word} de {label} annulée (retour franc sous le niveau)"
                continue
            touch = (m15.l[after] <= level + tol) if d > 0 else (m15.h[after] >= level - tol)
            t = smc._first(touch)
            if t is None or t + b + 1 < n - p["retest_bars"]:
                best_reason = f"Cassure {word} de {label} : en attente du retest"
                continue
            t += b + 1
            bottom, top = level - tol, level + tol
            conf = m5_confirmation(ctx, d, top, bottom)
            if not conf:
                best_reason = f"Retest de {label} après cassure, en attente de confirmation M5"
                continue
            ext = float(m15.l[t:].min()) if d > 0 else float(m15.h[t:].max())
            inv = min(ext, conf["extreme"], level - tol) if d > 0 else max(ext, conf["extreme"], level + tol)
            fvg = any(f["dir"] == d and f["created"] in (b, b + 1) for f in m15.fvgs)
            parts = {"displacement": True, "fvg": fvg, "price_action": conf["label"],
                     "order_block": any(o["dir"] == d and o["created"] >= b - 1 and o["invalid"] is None
                                        for o in m15.obs)}
            confirmations = [f"Cassure {word} de {label} ({level:.5g}) en clôture M15",
                             "Bougie d'impulsion (displacement)", f"Retest du niveau {bottom:.5g} – {top:.5g}",
                             f"H4 {'aligné' if tf['H4'].trend == d else 'neutre'}", conf["label"]]
            just = (f"Le prix a clôturé au-delà de {label} ({level:.5g}) avec une bougie d'impulsion, "
                    f"puis est revenu tester le niveau cassé sans le réintégrer. Confirmation M5 : "
                    f"{conf['label']}. Ancienne {'résistance devenue support' if d > 0 else 'support devenu résistance'}.")
            sig, why = finalize(ctx, "breakout", d, (bottom, top), inv, confirmations, parts, just)
            if sig:
                return sig, None
            best_reason = why
    return None, best_reason


ENGINES = {"trend": trend_following, "reversal": liquidity_reversal, "breakout": breakout_retest}


def context_summary(ctx):
    """Résumé lisible (structures, liquidités, zones) pour Telegram et le dashboard."""
    tf = ctx["tf"]
    m15 = tf["M15"]
    arrow = {1: "▲", -1: "▼", 0: "▬"}
    return {
        "price": ctx["price"], "session": ctx["session"],
        "structure": {k: arrow[t.trend] for k, t in tf.items()},
        "last_events": {k: (f"{t.st['events'][-1]['type']} {'haussier' if t.st['events'][-1]['dir'] > 0 else 'baissier'}"
                            if t.st["events"] else None) for k, t in tf.items()},
        "premium_discount_h1": smc.zone_position(ctx["price"], tf["H1"].range),
        "liquidity": {"PDH": ctx["pdh"], "PDL": ctx["pdl"],
                      "BSL_M15": [x["price"] for x in m15.pools["BSL"][:3]],
                      "SSL_M15": [x["price"] for x in m15.pools["SSL"][:3]],
                      "sessions": ctx["prev_sessions"]},
        "order_blocks": [{"dir": o["dir"], "bottom": o["bottom"], "top": o["top"]}
                         for o in m15.obs if o["invalid"] is None and o["created"] >= m15.n - 96][-4:],
        "fvgs": [{"dir": f["dir"], "bottom": f["bottom"], "top": f["top"]}
                 for f in m15.fvgs if f["invalid"] is None][-4:],
    }


def evaluate(key, frames, now, params=None, cache=None, engines=None):
    """Évalue les moteurs actifs. Les setups trouvés sont triés par score décroissant."""
    ctx = build_context(key, frames, now, params, cache)
    p = ctx["p"]
    names = engines or [k for k, on in p["engines"].items() if on]
    setups, status = [], {}
    for name in names:
        s, why = ENGINES[name](ctx)
        if s:
            setups.append(s)
            status[name] = "Setup trouvé"
        else:
            status[name] = why
    setups.sort(key=lambda s: s["score"], reverse=True)
    return {"setups": setups, "status": status, "ctx": ctx}
