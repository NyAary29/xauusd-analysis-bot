"""Analyse multi-timeframe : score pondéré, structure, FVG, niveaux et plan indicatif."""
import math
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import indicators as ind
from .config import (
    CHART_CANDLES, COMPONENT_WEIGHTS, DIRECTION_THRESHOLD, DISCLAIMER,
    ALL_MARKETS, MARKETS, STRATEGY, TF_WEIGHTS, TIMEFRAMES,
)
from .market_data import DerivMarketData, DerivUnavailable

# Pivots plus larges sur les grandes unités de temps (moins de bruit).
SWING_WIDTH = {"D1": 2, "H4": 3, "H1": 3, "M15": 3, "M5": 3}


def clip(x, lo=-1.0, hi=1.0):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return 0.0
    return max(lo, min(hi, float(x)))


def sign(x):
    return (x > 0) - (x < 0)


def decimals_for(pip_size):
    try:
        pip = float(pip_size)
        if pip > 0:
            return max(0, min(6, round(-math.log10(pip))))
    except (TypeError, ValueError):
        pass
    return 2


def trend_label(score):
    if score >= 50:
        return "Haussière forte"
    if score >= 30:
        return "Haussière"
    if score >= DIRECTION_THRESHOLD:
        return "Légèrement haussière"
    if score <= -50:
        return "Baissière forte"
    if score <= -30:
        return "Baissière"
    if score <= -DIRECTION_THRESHOLD:
        return "Légèrement baissière"
    return "Neutre"


def to_frame(rows):
    df = pd.DataFrame(rows)
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["open", "high", "low", "close"])
    return df.drop_duplicates("epoch").sort_values("epoch").reset_index(drop=True)


# --------------------------------------------------------------------------
# Une unité de temps
# --------------------------------------------------------------------------

def analyze_timeframe(tf, df, granularity, decimals, now):
    if df.empty:
        raise RuntimeError(f"{tf} : aucune bougie exploitable.")

    # La dernière bougie n'est exclue que si elle est encore en formation.
    forming = int(df["epoch"].iloc[-1]) + granularity > now
    current_price = float(df["close"].iloc[-1])
    done = df.iloc[:-1].reset_index(drop=True) if forming else df
    if len(done) < 60:
        raise RuntimeError(f"{tf} : historique insuffisant ({len(done)} bougies).")

    close = done["close"]
    e20, e50, e200 = ind.ema(close, 20), ind.ema(close, 50), ind.ema(close, 200)
    rsi = ind.rsi(close)
    _, _, hist = ind.macd(close)
    atr = ind.atr(done)
    adx, plus_di, minus_di = ind.adx(done)

    c = float(close.iloc[-1])
    v20, v50, v200 = float(e20.iloc[-1]), float(e50.iloc[-1]), float(e200.iloc[-1])
    a = float(atr.iloc[-1])
    r = float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else None
    h_now, h_prev = float(hist.iloc[-1]), float(hist.iloc[-2])
    adx_v = float(adx.iloc[-1]) if not pd.isna(adx.iloc[-1]) else None
    ema200_reliable = len(done) >= 250

    # --- Composantes du score (chacune entre -1 et +1) ---
    stack = (sign(c - v20) + sign(v20 - v50) + sign(v50 - v200) + sign(c - v200)) / 4
    slope = clip((v50 - float(e50.iloc[-11])) / a) if a else 0.0

    highs, lows = ind.swing_points(done, SWING_WIDTH[tf], SWING_WIDTH[tf])
    structure = ind.market_structure(highs, lows, c)

    if h_now > 0:
        macd_s = 1.0 if h_now >= h_prev else 0.5
    elif h_now < 0:
        macd_s = -1.0 if h_now <= h_prev else -0.5
    else:
        macd_s = 0.0
    rsi_s = clip((r - 50) / 25) if r is not None else 0.0

    components = {
        "ema_stack": stack, "ema_slope": slope, "structure": structure["score"],
        "macd": macd_s, "rsi": rsi_s,
    }
    score = round(100 * sum(COMPONENT_WEIGHTS[k] * v for k, v in components.items()))

    # --- Faits lisibles, utilisés pour expliquer le score ---
    facts = []
    facts.append(f"prix {'au-dessus' if c > v200 else 'en dessous'} de l'EMA200")
    if v20 > v50 > v200:
        facts.append("EMA 20 > 50 > 200")
    elif v20 < v50 < v200:
        facts.append("EMA 20 < 50 < 200")
    facts.append("structure " + structure["label"].split(" (")[0].lower())
    if structure["event"]:
        facts.append(structure["event"])
    facts.append("MACD " + ("haussier" if h_now > 0 else "baissier"))

    fvgs = ind.find_fvgs(done, a)
    rnd = lambda x: None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), decimals)

    return {
        "tf": tf,
        "score": int(score),
        "trend": trend_label(score),
        "price": rnd(current_price),
        "close": rnd(c),
        "ema20": rnd(v20), "ema50": rnd(v50), "ema200": rnd(v200),
        "ema200_reliable": ema200_reliable,
        "rsi14": None if r is None else round(r, 1),
        "rsi14_prev": None if pd.isna(rsi.iloc[-2]) else round(float(rsi.iloc[-2]), 1),
        "macd_hist": rnd(h_now),
        "macd": "Haussier" if h_now > 0 else "Baissier",
        "atr14": rnd(a),
        "adx14": None if adx_v is None else round(adx_v, 1),
        "di_plus": rnd(plus_di.iloc[-1]), "di_minus": rnd(minus_di.iloc[-1]),
        "regime": ("Tendance" if adx_v and adx_v >= 25 else
                   "Range" if adx_v is not None and adx_v < 20 else "Tendance faible"),
        "structure": structure["label"],
        "structure_event": structure["event"],
        "swing_high": rnd(structure["swing_high"]),
        "swing_low": rnd(structure["swing_low"]),
        "components": {k: round(v, 2) for k, v in components.items()},
        "facts": facts,
        "fvgs": [{**f, "bottom": rnd(f["bottom"]), "top": rnd(f["top"])} for f in fvgs],
        "swing_highs": [rnd(p) for _, p in highs[-8:]],
        "swing_lows": [rnd(p) for _, p in lows[-8:]],
        "range_high": rnd(done["high"].tail(STRATEGY["range_lookback_h1"]).max()),
        "range_low": rnd(done["low"].tail(STRATEGY["range_lookback_h1"]).min()),
        # Plus haut / plus bas des bougies précédant la dernière clôturée (cassure).
        "prior_high": rnd(done["high"].iloc[-1 - STRATEGY["breakout_lookback"]:-1].max()),
        "prior_low": rnd(done["low"].iloc[-1 - STRATEGY["breakout_lookback"]:-1].min()),
        "last_completed_candle_epoch": int(done["epoch"].iloc[-1]),
        "candles_used": int(len(done)),
        "stale": now - (int(done["epoch"].iloc[-1]) + granularity) > 3 * granularity,
        "recent": [
            {"epoch": int(x.epoch), "open": rnd(x.open), "high": rnd(x.high),
             "low": rnd(x.low), "close": rnd(x.close)}
            for x in done.tail(6).itertuples()
        ],
        "_frame": df,  # retiré avant publication
        "_ema": (e20, e50, e200, done["epoch"]),
    }


# --------------------------------------------------------------------------
# Synthèse multi-timeframe
# --------------------------------------------------------------------------

def bias_from(score, aligned, total, htf_against):
    """Libellé du biais. Une opposition nette de D1/H4 retire un niveau."""
    direction = sign(score) if abs(score) >= DIRECTION_THRESHOLD else 0
    if direction == 0:
        return 0, 0, "Neutre / range"
    strength = 3 if abs(score) >= 50 and aligned >= total - 1 else 2 if abs(score) >= 30 else 1
    if htf_against:
        strength -= 1
    word = "Haussier" if direction > 0 else "Baissier"
    if strength <= 0:
        return 0, 0, f"Neutre (rebond {word.lower()} contre la tendance de fond)"
    return direction, strength, f"{word} " + {1: "faible", 2: "modéré", 3: "fort"}[strength]


def collect_levels(tfs, price, atr_ref, decimals):
    """Supports/résistances les plus proches (pivots H1/H4/D1 et veille)."""
    candidates = []
    for tf in ("D1", "H4", "H1"):
        t = tfs.get(tf)
        if not t:
            continue
        candidates += [(p, f"Sommet {tf}") for p in t["swing_highs"] if p]
        candidates += [(p, f"Creux {tf}") for p in t["swing_lows"] if p]
    d1 = tfs.get("D1")
    if d1 is not None:
        frame = d1["_frame"]
        prev = frame.iloc[-2] if len(frame) >= 2 else None
        if prev is not None:
            candidates.append((float(prev["high"]), "Plus haut de la veille"))
            candidates.append((float(prev["low"]), "Plus bas de la veille"))

    merge = 0.3 * atr_ref if atr_ref else 0

    def pick(items, reverse):
        items = sorted(items, key=lambda x: x[0], reverse=reverse)
        out = []
        for p, src in items:
            if out and abs(out[-1]["price"] - p) <= merge:
                if src not in out[-1]["source"]:
                    out[-1]["source"] += " · " + src
                continue
            out.append({"price": round(p, decimals), "source": src})
            if len(out) == 3:
                break
        return out

    above = [(p, s) for p, s in candidates if p > price]
    below = [(p, s) for p, s in candidates if p < price]
    return {"resistances": pick(above, False), "supports": pick(below, True)}


def nearest_fvg(tfs, kind, price, tf_order=("M15", "H1")):
    best = None
    for tf in tf_order:
        for f in tfs[tf]["fvgs"]:
            if f["type"] != kind:
                continue
            below = kind == "haussier" and f["top"] <= price
            above = kind == "baissier" and f["bottom"] >= price
            if not (below or above):
                continue
            dist = abs(price - (f["top"] if kind == "haussier" else f["bottom"]))
            if best is None or dist < best[0]:
                best = (dist, {**f, "tf": tf})
    return best[1] if best else None


def build_plan(direction, tfs, levels, price, decimals):
    """Plan de trade indicatif basé sur le H1 : zone, invalidation, objectifs."""
    h1 = tfs["H1"]
    atr = h1["atr14"] or 0
    r = lambda x: round(x, decimals)

    if direction == 0:
        res = levels["resistances"][0]["price"] if levels["resistances"] else None
        sup = levels["supports"][0]["price"] if levels["supports"] else None
        return {
            "action": "Attendre",
            "text": ("Ne pas prendre de position. "
                     + (f"Attendre une clôture H1 au-dessus de {res} pour un scénario acheteur "
                        f"ou sous {sup} pour un scénario vendeur." if res and sup else "")),
        }

    bull = direction > 0
    kind = "haussier" if bull else "baissier"
    fvg = nearest_fvg(tfs, kind, price)
    max_dist = 2.5 * atr

    if fvg and abs(price - (fvg["top"] if bull else fvg["bottom"])) <= max_dist:
        zone = (fvg["bottom"], fvg["top"])
        zone_src = f"FVG {fvg['tf']} non comblé"
    else:
        ema = h1["ema20"]
        if (bull and ema < price) or (not bull and ema > price):
            zone = (ema - 0.25 * atr, ema + 0.25 * atr)
            zone_src = "retour sur l'EMA20 H1"
        else:
            zone = (price - 0.25 * atr, price + 0.25 * atr)
            zone_src = "prix actuel (déjà en zone d'EMA20 H1)"

    entry = (zone[0] + zone[1]) / 2
    if bull:
        swing = h1["swing_low"] if h1["swing_low"] and h1["swing_low"] < zone[0] else zone[0] - atr
        stop = min(swing, zone[0]) - 0.3 * atr
        targets = [lv["price"] for lv in levels["resistances"] if lv["price"] > entry]
    else:
        swing = h1["swing_high"] if h1["swing_high"] and h1["swing_high"] > zone[1] else zone[1] + atr
        stop = max(swing, zone[1]) + 0.3 * atr
        targets = [lv["price"] for lv in levels["supports"] if lv["price"] < entry]

    # Stop trop serré = sorti par le bruit : distance minimale en ATR H1.
    min_risk = STRATEGY["sl_atr_min"] * atr
    if abs(entry - stop) < min_risk:
        stop = entry - min_risk if bull else entry + min_risk
    risk = abs(entry - stop)
    if risk <= 0:
        return {"action": "Attendre", "text": "Plan non calculable (risque nul)."}
    min_target = entry + (STRATEGY["tp1_rr_min"] * risk * (1 if bull else -1))
    good = [t for t in targets if (t >= min_target if bull else t <= min_target)]
    tp1 = good[0] if good else min_target
    tp2 = entry + STRATEGY["tp2_rr"] * risk * (1 if bull else -1)
    if (bull and tp2 <= tp1) or (not bull and tp2 >= tp1):
        tp2 = tp1 + (risk if bull else -risk)

    extended = abs(price - h1["ema20"]) > 1.5 * atr if atr else False
    rsi_h1 = h1["rsi14"] or 50
    if (bull and rsi_h1 >= 70) or (not bull and rsi_h1 <= 30) or extended:
        timing = ("Prix étendu (RSI H1 extrême ou loin de l'EMA20) : ne pas entrer au prix actuel, "
                  "attendre le retour dans la zone.")
    else:
        timing = "Attendre le retour dans la zone puis la bougie de confirmation."

    trigger = {
        "candle": ("clôture M15 {} dans la zone ou BOS {} M5"),
        "strict": ("bougie M15 de rejet ou englobante {} dans la zone, ou BOS {} M5"),
        "strict_m15": ("bougie M15 de rejet ou englobante {} dans la zone"),
    }[STRATEGY["confirmation"]].format(*(["haussière", "haussier"] if bull else ["baissière", "baissier"]))
    return {
        "action": "Achat sur repli" if bull else "Vente sur rebond",
        "zone": [r(zone[0]), r(zone[1])],
        "zone_source": zone_src,
        "trigger": trigger,
        "stop": r(stop),
        "tp1": r(tp1),
        "tp2": r(tp2),
        "rr_tp1": round(abs(tp1 - entry) / risk, 1),
        "rr_tp2": round(abs(tp2 - entry) / risk, 1),
        "timing": timing,
    }


def build_reversal_plan(tfs, levels, price, decimals):
    """Retournement : CHoCH sur le H1 confirmé par un M15 fort dans le nouveau sens.

    Zone : FVG M15 ou EMA20 M15 du côté du rebond ; stop au-delà du dernier pivot M15."""
    h1, m15 = tfs["H1"], tfs["M15"]
    event = h1["structure_event"] or ""
    d = 1 if event == "CHoCH haussier" else -1 if event == "CHoCH baissier" else 0
    if not d or m15["score"] * d < STRATEGY["reversal_min_m15"] or h1["score"] * d < STRATEGY["reversal_min_h1"]:
        return None
    bull = d > 0
    atr, atr15 = h1["atr14"] or 0, m15["atr14"] or 0
    if not atr or not atr15:
        return None
    r = lambda x: round(x, decimals)
    fvg = nearest_fvg(tfs, "haussier" if bull else "baissier", price, tf_order=("M15",))
    if fvg and abs(price - (fvg["top"] if bull else fvg["bottom"])) <= 1.5 * atr:
        zone, src = (fvg["bottom"], fvg["top"]), "FVG M15 non comblé"
    else:
        ema = m15["ema20"]
        center = ema if (ema < price if bull else ema > price) else price
        zone, src = (center - 0.25 * atr15, center + 0.25 * atr15), "retour sur l'EMA20 M15"
    entry = (zone[0] + zone[1]) / 2
    if bull:
        swing = m15["swing_low"] if m15["swing_low"] and m15["swing_low"] < zone[0] else zone[0] - atr15
        stop = min(swing, zone[0]) - 0.3 * atr
    else:
        swing = m15["swing_high"] if m15["swing_high"] and m15["swing_high"] > zone[1] else zone[1] + atr15
        stop = max(swing, zone[1]) + 0.3 * atr
    if abs(entry - stop) < STRATEGY["sl_atr_min"] * atr:
        stop = entry - d * STRATEGY["sl_atr_min"] * atr
    risk = abs(entry - stop)
    min_target = entry + d * STRATEGY["tp1_rr_min"] * risk
    targets = [lv["price"] for lv in (levels["resistances"] if bull else levels["supports"])]
    good = [t for t in targets if (t >= min_target if bull else t <= min_target)]
    tp1 = good[0] if good else min_target
    tp2 = entry + d * STRATEGY["tp2_rr"] * risk
    if (tp2 - tp1) * d <= 0:
        tp2 = tp1 + d * risk
    return {
        "kind": "reversal",
        "direction": d,
        "action": "Retournement : achat sur repli" if bull else "Retournement : vente sur rebond",
        "zone": [r(zone[0]), r(zone[1])],
        "zone_source": src,
        "trigger": f"bougie M15 de rejet ou englobante {'haussière' if bull else 'baissière'} dans la zone",
        "stop": r(stop), "tp1": r(tp1), "tp2": r(tp2),
        "rr_tp1": round(abs(tp1 - entry) / risk, 1), "rr_tp2": round(abs(tp2 - entry) / risk, 1),
        "timing": (f"{event} en H1 : le H4 n'a pas encore suivi, trade contre la tendance de fond. "
                   "Attendre le rebond dans la zone puis la bougie de confirmation."),
    }


def build_range_plan(tfs, decimals):
    """Plan « range » quand il n'y a pas de tendance : bornes des dernières bougies H1."""
    h1, h4 = tfs["H1"], tfs["H4"]
    atr = h1["atr14"] or 0
    if not atr or (h1["adx14"] or 99) >= STRATEGY["range_max_adx_h1"] \
            or (h4["adx14"] or 99) >= STRATEGY["range_max_adx_h4"]:
        return None
    lo, hi = h1["range_low"], h1["range_high"]
    height = hi - lo
    if not STRATEGY["range_min_atr"] * atr <= height <= STRATEGY["range_max_atr"] * atr:
        return None
    band = STRATEGY["range_band"] * height
    r = lambda x: round(x, decimals)
    return {
        "kind": "range",
        "action": "Range : vendre en haut, acheter en bas",
        "range": [r(lo), r(hi)],
        "sell_zone": [r(hi - band), r(hi)],
        "buy_zone": [r(lo), r(lo + band)],
        "mid": r((lo + hi) / 2),
        "text": (f"Pas de tendance (ADX H1 {h1['adx14']}, H4 {h4['adx14']}). Range {r(lo)} – {r(hi)} : "
                 f"vente sur bougie de rejet M15 entre {r(hi - band)} et {r(hi)}, achat sur rejet "
                 f"entre {r(lo)} et {r(lo + band)}. Objectif : milieu du range ({r((lo + hi) / 2)})."),
    }


def _targets(levels, bull, entry, risk, tp1_rr, tp2_rr):
    """TP1 : premier niveau au-delà de tp1_rr (sinon tp1_rr) ; TP2 à tp2_rr."""
    d = 1 if bull else -1
    min_target = entry + d * tp1_rr * risk
    lv = [x["price"] for x in (levels["resistances"] if bull else levels["supports"])]
    good = [t for t in lv if (t - min_target) * d >= 0]
    tp1 = good[0] if good else min_target
    tp2 = entry + d * tp2_rr * risk
    if (tp2 - tp1) * d <= 0:
        tp2 = tp1 + d * risk
    return tp1, tp2


def build_scalp_plan(tfs, levels, price, decimals):
    """Scalping : tendance M15 nette (H1 pas contre), entrée sur repli vers l'EMA20 M15,
    confirmée par une bougie de rejet M5. Stop et objectifs en ATR M15, trade court."""
    p = STRATEGY
    m15, m5, h1 = tfs["M15"], tfs["M5"], tfs["H1"]
    s15 = m15["score"]
    d = 1 if s15 >= p["scalp_min_m15"] else -1 if s15 <= -p["scalp_min_m15"] else 0
    if not d or m5["score"] * d < p["scalp_min_m5"] or h1["score"] * d < p["scalp_min_h1"]:
        return None
    atr = m15["atr14"] or 0
    if not atr:
        return None
    bull = d > 0
    r = lambda x: round(x, decimals)
    ema = m15["ema20"]
    center = ema if (ema < price if bull else ema > price) else price
    zone = (center - 0.25 * atr, center + 0.25 * atr)
    entry = (zone[0] + zone[1]) / 2
    swing = m15["swing_low"] if bull else m15["swing_high"]
    if swing and (swing - zone[0] < 0 if bull else swing - zone[1] > 0) and abs(entry - swing) <= 3 * atr:
        stop = swing - d * 0.2 * atr
    else:
        stop = entry - d * 1.5 * atr
    if abs(entry - stop) < p["scalp_sl_atr_min"] * atr:
        stop = entry - d * p["scalp_sl_atr_min"] * atr
    risk = abs(entry - stop)
    tp1, tp2 = _targets(levels, bull, entry, risk, p["scalp_tp1_rr"], p["scalp_tp2_rr"])
    if p.get("scalp_fixed_sl"):
        # Stop et objectif fixes, en unités de prix (or : 1 = 1 $ pour 0.01 lot), depuis le prix actuel.
        entry = price
        stop = price - d * p["scalp_fixed_sl"]
        tp1 = tp2 = price + d * p["scalp_fixed_tp"]
        risk = p["scalp_fixed_sl"]
    return {
        "kind": "scalp", "direction": d,
        "action": "Scalping : achat sur repli M15" if bull else "Scalping : vente sur rebond M15",
        "zone": [r(zone[0]), r(zone[1])], "zone_source": "EMA20 M15",
        "trigger": f"bougie M5 de rejet ou englobante {'haussière' if bull else 'baissière'} dans la zone",
        "stop": r(stop), "tp1": r(tp1), "tp2": r(tp2),
        "rr_tp1": round(abs(tp1 - entry) / risk, 1), "rr_tp2": round(abs(tp2 - entry) / risk, 1),
        "timing": f"Trade court : clôturé au plus tard après {p['scalp_max_hours']} h.",
    }


def build_breakout_plan(tfs, levels, price, decimals):
    """Cassure : la dernière bougie H1 clôture au-delà du plus haut (plus bas) des
    `breakout_lookback` bougies précédentes, avec un vrai corps, H4 pas contre."""
    p = STRATEGY
    h1, h4 = tfs["H1"], tfs["H4"]
    atr = h1["atr14"] or 0
    last = h1["recent"][-1] if h1.get("recent") else None
    if not atr or not last or h1["prior_high"] is None:
        return None
    rng = last["high"] - last["low"]
    body = abs(last["close"] - last["open"])
    if rng <= 0 or body < p["breakout_min_body"] * rng:
        return None
    if last["close"] > h1["prior_high"] and last["close"] > last["open"]:
        d, lvl = 1, h1["prior_high"]
    elif last["close"] < h1["prior_low"] and last["close"] < last["open"]:
        d, lvl = -1, h1["prior_low"]
    else:
        return None
    if h4["score"] * d < p["breakout_min_h4"] or abs(last["close"] - lvl) > p["breakout_max_ext"] * atr:
        return None
    bull = d > 0
    r = lambda x: round(x, decimals)
    entry = price
    stop = min(last["low"], lvl - 0.5 * atr) if bull else max(last["high"], lvl + 0.5 * atr)
    if abs(entry - stop) < p["sl_atr_min"] * atr:
        stop = entry - d * p["sl_atr_min"] * atr
    risk = abs(entry - stop)
    tp1, tp2 = _targets(levels, bull, entry, risk, p["breakout_tp1_rr"], p["breakout_tp2_rr"])
    zone = sorted([lvl, last["close"]])
    return {
        "kind": "breakout", "direction": d, "level": r(lvl),
        "candle_epoch": last["epoch"],
        "action": "Cassure haussière" if bull else "Cassure baissière",
        "zone": [r(zone[0]), r(zone[1])], "zone_source": f"cassure du {'plus haut' if bull else 'plus bas'} H1",
        "trigger": f"clôture H1 {'au-dessus' if bull else 'en dessous'} de {r(lvl)}",
        "stop": r(stop), "tp1": r(tp1), "tp2": r(tp2),
        "rr_tp1": round(abs(tp1 - entry) / risk, 1), "rr_tp2": round(abs(tp2 - entry) / risk, 1),
        "timing": "Entrée dans l'heure qui suit la clôture de cassure.",
    }


def build_rsi_plan(tfs, levels, price, decimals):
    """RSI : sortie d'une zone extrême sur la dernière bougie clôturée de `rsi_tf`.

    Stop au-delà de l'extrême des 6 dernières bougies, au moins sl_atr_min ATR."""
    p = STRATEGY
    t = tfs[p["rsi_tf"]]
    now_, prev, atr = t["rsi14"], t.get("rsi14_prev"), t["atr14"] or 0
    low, high = p["rsi_low"], 100 - p["rsi_low"]
    if now_ is None or prev is None or not atr:
        return None
    if prev <= low < now_:
        d, lvl = 1, low
    elif prev >= high > now_:
        d, lvl = -1, high
    else:
        return None
    if p["rsi_min_h4"] is not None and tfs["H4"]["score"] * d < p["rsi_min_h4"]:
        return None
    bull = d > 0
    r = lambda x: round(x, decimals)
    stop = (min(c["low"] for c in t["recent"]) - 0.2 * atr if bull
            else max(c["high"] for c in t["recent"]) + 0.2 * atr)
    if (price - stop) * d < p["sl_atr_min"] * atr:
        stop = price - d * p["sl_atr_min"] * atr
    risk = abs(price - stop)
    tp1, tp2 = _targets(levels, bull, price, risk, p["rsi_tp1_rr"], p["rsi_tp2_rr"])
    last = t["recent"][-1]
    return {
        "kind": "rsi", "direction": d, "candle_epoch": last["epoch"],
        "action": "RSI : achat en sortie de survente" if bull else "RSI : vente en sortie de surachat",
        "zone": [r(last["low"]), r(last["high"])], "zone_source": f"bougie {p['rsi_tf']} du signal RSI",
        "trigger": f"RSI {p['rsi_tf']} repassé {'au-dessus' if bull else 'en dessous'} de {lvl} ({prev} → {now_})",
        "stop": r(stop), "tp1": r(tp1), "tp2": r(tp2),
        "rr_tp1": round(abs(tp1 - price) / risk, 1), "rr_tp2": round(abs(tp2 - price) / risk, 1),
        "timing": "Entrée dans les 30 minutes qui suivent la clôture de la bougie.",
    }


def explain(tfs, direction, global_score):
    """Phrase de synthèse + liste des raisons, en français."""
    order = list(TIMEFRAMES)
    with_dir = [tf for tf in order if direction and sign(tfs[tf]["score"]) == direction
                and abs(tfs[tf]["score"]) >= DIRECTION_THRESHOLD]
    against = [tf for tf in order if direction and sign(tfs[tf]["score"]) == -direction
               and abs(tfs[tf]["score"]) >= DIRECTION_THRESHOLD]
    neutral = [tf for tf in order if tf not in with_dir and tf not in against]

    reasons = [f"{tf} {tfs[tf]['trend'].lower()} ({tfs[tf]['score']:+d}) : " + ", ".join(tfs[tf]["facts"])
               for tf in order]

    if direction == 0:
        ups = [tf for tf in order if tfs[tf]["score"] >= DIRECTION_THRESHOLD]
        downs = [tf for tf in order if tfs[tf]["score"] <= -DIRECTION_THRESHOLD]
        if ups and downs:
            summary = (f"Unités de temps en désaccord : {', '.join(ups)} à la hausse, "
                       f"{', '.join(downs)} à la baisse. Les signaux s'annulent "
                       f"(score global {global_score:+d}).")
        else:
            summary = f"Aucune direction nette (score global {global_score:+d}) : marché en range ou en hésitation."
        return summary, reasons, {"with": ups, "against": downs, "neutral": neutral}

    word = "hausse" if direction > 0 else "baisse"
    summary = f"Biais à la {word} porté par {', '.join(with_dir)}."
    higher = [tf for tf in ("D1", "H4") if tf in against or tf in neutral]
    if higher:
        detail = []
        for tf in higher:
            t = tfs[tf]
            pos = "sous" if t["close"] < t["ema200"] else "au-dessus de"
            detail.append(f"{tf} {t['trend'].lower()} (prix {pos} l'EMA200 à {t['ema200']})")
        summary += (" Attention : " + " ; ".join(detail) +
                    ". Le mouvement va contre la tendance de fond, prudence et objectifs courts.")
    elif against:
        summary += f" Les petites unités ({', '.join(against)}) corrigent : attendre leur réalignement."
    return summary, reasons, {"with": with_dir, "against": against, "neutral": neutral}


def warnings_for(tfs, market_open, decimals):
    out = []
    if not market_open:
        out.append("Marché fermé : les données ne bougent pas, l'analyse reprendra à la réouverture.")
    for tf in ("H1", "M15"):
        r = tfs[tf]["rsi14"]
        if r is not None and r >= 70:
            out.append(f"RSI {tf} à {r} : surachat, risque de repli, éviter d'acheter en chasse.")
        elif r is not None and r <= 30:
            out.append(f"RSI {tf} à {r} : survente, risque de rebond, éviter de vendre en chasse.")
    h1 = tfs["H1"]
    if h1["atr14"] and abs(h1["price"] - h1["ema20"]) > 2 * h1["atr14"]:
        out.append("Prix à plus de 2 ATR de l'EMA20 H1 : mouvement étendu.")
    if all((tfs[tf]["adx14"] or 0) < 20 for tf in ("H4", "H1")):
        out.append("ADX H4 et H1 sous 20 : pas de tendance, privilégier les bornes du range.")
    for tf in TIMEFRAMES:
        if not tfs[tf]["ema200_reliable"]:
            out.append(f"EMA200 {tf} calculée sur peu de bougies ({tfs[tf]['candles_used']}) : à prendre avec recul.")
    return out


def session_now(dt):
    h = dt.hour
    if 12 <= h < 16:
        return "Chevauchement Londres / New York (forte liquidité)"
    if 7 <= h < 12:
        return "Session de Londres"
    if 16 <= h < 21:
        return "Session de New York"
    if 0 <= h < 7 or h >= 23:
        return "Session asiatique (liquidité plus faible)"
    return "Entre deux sessions (liquidité faible)"


def chart_payload(h1):
    frame = h1["_frame"].tail(CHART_CANDLES)
    e20, e50, e200, epochs = h1["_ema"]
    keep = set(frame["epoch"].astype(int))
    def series(s):
        return [{"time": int(t), "value": round(float(v), 6)}
                for t, v in zip(epochs, s) if int(t) in keep and not pd.isna(v)]
    return {
        "tf": "H1",
        "candles": [{"time": int(x.epoch), "open": float(x.open), "high": float(x.high),
                     "low": float(x.low), "close": float(x.close)} for x in frame.itertuples()],
        "ema20": series(e20), "ema50": series(e50), "ema200": series(e200),
    }


def analyze_frames(key, frames, decimals, now, market_open=True, cache=None, chart=True):
    """Analyse complète d'un marché à partir de ses bougies (une DataFrame par UT).

    Fonction pure, utilisée en direct et par le backtest. `cache` (dict) permet
    de réutiliser l'analyse d'une UT dont aucune nouvelle bougie n'a clôturé."""
    cfg = ALL_MARKETS[key]
    tfs = {}
    for tf, (seconds, _count) in TIMEFRAMES.items():
        df = frames[tf]
        last = int(df["epoch"].iloc[-1]) if len(df) else None
        memo_key = (tf, last, last is not None and last + seconds > now)
        if cache is not None and memo_key in cache:
            tfs[tf] = cache[memo_key]
            continue
        tfs[tf] = analyze_timeframe(tf, df, seconds, decimals, now)
        if cache is not None:
            if not chart:  # mémoire : seules les bougies D1 servent ensuite (veille)
                tfs[tf].pop("_ema", None)
                if tf != "D1":
                    tfs[tf].pop("_frame", None)
            cache[memo_key] = tfs[tf]

    global_score = round(sum(TF_WEIGHTS[tf] * tfs[tf]["score"] for tf in TIMEFRAMES))
    direction = sign(global_score) if abs(global_score) >= DIRECTION_THRESHOLD else 0
    aligned = sum(1 for tf in TIMEFRAMES
                  if direction and sign(tfs[tf]["score"]) == direction
                  and abs(tfs[tf]["score"]) >= DIRECTION_THRESHOLD)
    htf_against = bool(direction) and any(
        sign(tfs[tf]["score"]) == -direction and abs(tfs[tf]["score"]) >= 30 for tf in ("D1", "H4"))
    direction, strength, bias = bias_from(global_score, aligned, len(TIMEFRAMES), htf_against)

    price = tfs["M5"]["price"]
    levels = collect_levels(tfs, price, tfs["H1"]["atr14"], decimals)
    summary, reasons, alignment = explain(tfs, direction, global_score)
    plan = build_plan(direction if strength >= STRATEGY["min_strength"] else 0, tfs, levels, price, decimals)
    if "text" in plan:
        prefix = ("Biais trop faible pour un plan d'entrée." if direction and strength < STRATEGY["min_strength"]
                  else "Pas de direction claire.")
        plan["text"] = f"{prefix} {plan['text']}".strip()

    if "zone" not in plan and STRATEGY.get("reversal_enabled"):
        plan = build_reversal_plan(tfs, levels, price, decimals) or plan
    if "zone" not in plan and STRATEGY.get("range_enabled"):
        plan = build_range_plan(tfs, decimals) or plan

    # Setups supplémentaires, détectés en plus du plan principal.
    setups = []
    if STRATEGY.get("breakout_enabled"):
        setups.append(build_breakout_plan(tfs, levels, price, decimals))
    if STRATEGY.get("scalp_enabled") and key in (STRATEGY.get("scalp_markets") or [key]):
        setups.append(build_scalp_plan(tfs, levels, price, decimals))
    if STRATEGY.get("rsi_enabled"):
        setups.append(build_rsi_plan(tfs, levels, price, decimals))
    setups = [s for s in setups if s]

    fvg_up = nearest_fvg(tfs, "haussier", price)
    fvg_down = nearest_fvg(tfs, "baissier", price)
    public_tfs = {tf: {k: v for k, v in t.items() if not k.startswith("_")} for tf, t in tfs.items()}

    return {
        "key": key,
        "label": cfg["label"],
        "emoji": cfg["emoji"],
        "decimals": decimals,
        "pip": cfg["pip"],
        "market_open": market_open,
        "price": price,
        "score": int(global_score),
        "direction": direction,
        "bias": bias,
        "strength": strength,
        "aligned": aligned,
        "total_tf": len(TIMEFRAMES),
        "alignment": alignment,
        "summary": summary,
        "reasons": reasons,
        "warnings": warnings_for(tfs, market_open, decimals),
        "plan": plan,
        "setups": setups,
        "levels": levels,
        "fvg": {"haussier": fvg_up, "baissier": fvg_down},
        "timeframes": public_tfs,
        "chart": chart_payload(tfs["H1"]) if chart else None,
        "_m5": tfs["M5"].get("_frame"),  # bougies M5 pour le suivi des signaux, retiré avant publication
    }


def analyze_market(api, key, info, now):
    decimals = decimals_for(info.get("pip_size"))
    frames = {tf: to_frame(api.candles(info["symbol"], seconds, count))
              for tf, (seconds, count) in TIMEFRAMES.items()}
    market_open = bool(info.get("open", True)) and not info.get("suspended")
    m = analyze_frames(key, frames, decimals, now, market_open)
    m["symbol"] = info["symbol"]
    m["_frames"] = frames  # bougies brutes pour le test ICT/SMC (app/shadow.py), retiré avant publication
    return m


def build_report():
    api = DerivMarketData()
    now_dt = datetime.now(timezone.utc)
    now = int(time.time())
    resolved = api.resolve_markets(MARKETS)
    markets = {}
    outages = 0
    for key, info in resolved.items():
        if "error" in info:
            markets[key] = {"key": key, "label": MARKETS[key]["label"], "error": info["error"]}
            continue
        try:
            markets[key] = analyze_market(api, key, info, now)
        except Exception as exc:  # un marché en échec ne bloque pas les autres
            print(f"[Analyse] {key} : échec : {type(exc).__name__}: {exc}")
            outages += isinstance(exc, DerivUnavailable)
            markets[key] = {"key": key, "label": MARKETS[key]["label"], "error": str(exc)}
    if all("error" in m for m in markets.values()):
        # Panne de Deriv seulement si elle explique tous les échecs : un bug reste une erreur.
        error = DerivUnavailable if outages == len(markets) else RuntimeError
        raise error("Aucun marché n'a pu être analysé.")
    return {
        "version": 2,
        "created_at": now_dt.isoformat(),
        "session": session_now(now_dt),
        "markets": markets,
        "disclaimer": DISCLAIMER,
    }
