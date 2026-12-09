"""Détections ICT / SMC à règles explicites et testables.

Toutes les fonctions reçoivent une DataFrame de bougies **déjà clôturées**
(colonnes open, high, low, close, epoch, de la plus ancienne à la plus récente)
et n'utilisent jamais une bougie postérieure à celle qu'elles évaluent :
un pivot n'existe qu'à partir de la bougie qui le confirme, un FVG qu'à la
clôture de sa troisième bougie, un Order Block qu'à la cassure de structure.

Règles (ATR = ATR 14 de Wilder de la même unité de temps) :

Price action
- Bougie englobante haussière : bougie verte dont le corps couvre celui de la
  bougie rouge précédente (clôture >= ouverture précédente, ouverture <= clôture
  précédente). Symétrique en baissier.
- Pin bar haussière : corps <= 1/3 de la hauteur, mèche basse >= 60 % de la
  hauteur, clôture dans la moitié haute.
- Bougie de rejet haussière : verte, clôture dans les 40 % hauts de la bougie,
  mèche basse >= 30 % de la hauteur.
- Displacement : corps >= `disp_atr` x ATR et corps >= 60 % de la hauteur.

Structure
- Pivot (swing) : sommet strictement plus haut que les `left` bougies avant et
  au moins aussi haut que les `right` bougies après ; confirmé `right` bougies
  plus tard. Libellé HH/LH (sommet plus haut / plus bas que le précédent),
  HL/LL pour les creux.
- BOS haussier : clôture au-dessus du dernier sommet confirmé non cassé alors
  que la tendance de structure est déjà haussière (ou indéfinie).
- CHoCH haussier : même cassure alors que la tendance était baissière.
- MSS : CHoCH dont la jambe de cassure contient un displacement.

Institutionnel
- Order Block haussier : à chaque cassure haussière, dernière bougie rouge
  parmi le creux de la jambe et les 3 bougies qui le précèdent (à défaut, la
  bougie du creux). Zone = plus bas – plus haut de cette bougie. Invalidé par
  une clôture sous la zone : il devient alors un Breaker Block baissier.
- FVG haussier : plus bas de la bougie 3 > plus haut de la bougie 1, écart
  >= `min_gap_atr` x ATR. Invalidé par une clôture sous son bas : il devient
  un Inverse FVG (IFVG) baissier.
- Premium / Discount : position du prix dans le dernier range (dernier sommet
  et dernier creux confirmés, étendus aux extrêmes atteints depuis) ;
  Equilibrium = 50 %.

Liquidité
- BSL / SSL : sommets / creux confirmés encore non pris (aucune mèche au-delà
  depuis leur confirmation), plus le plus haut / plus bas de la veille (PDH /
  PDL) et de la session précédente.
- Equal Highs / Lows : deux sommets (creux) non pris à moins de `eq_tol_atr` x
  ATR l'un de l'autre.
- Liquidity sweep (stop hunt) : première bougie dont la mèche dépasse un niveau
  de liquidité et qui clôture de nouveau en deçà. Si la première bougie qui
  dépasse le niveau clôture au-delà, c'est une cassure, pas un sweep.
"""
from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np

from .indicators import atr as atr_series, swing_points

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


def arrays(df):
    return (df["open"].to_numpy(float), df["high"].to_numpy(float),
            df["low"].to_numpy(float), df["close"].to_numpy(float),
            df["epoch"].to_numpy(np.int64))


def atr_array(df, period=14):
    return atr_series(df, period).to_numpy(float)


# --------------------------------------------------------------------------
# Price action
# --------------------------------------------------------------------------

def engulfing(o, h, l, c, j, d):
    if j < 1:
        return False
    if d > 0:
        return c[j] > o[j] and c[j - 1] < o[j - 1] and c[j] >= o[j - 1] and o[j] <= c[j - 1]
    return c[j] < o[j] and c[j - 1] > o[j - 1] and c[j] <= o[j - 1] and o[j] >= c[j - 1]


def pin_bar(o, h, l, c, j, d):
    rng = h[j] - l[j]
    if rng <= 0:
        return False
    body = abs(c[j] - o[j])
    if body > rng / 3:
        return False
    if d > 0:
        return min(o[j], c[j]) - l[j] >= 0.6 * rng and c[j] >= l[j] + 0.5 * rng
    return h[j] - max(o[j], c[j]) >= 0.6 * rng and c[j] <= h[j] - 0.5 * rng


def rejection(o, h, l, c, j, d):
    rng = h[j] - l[j]
    if rng <= 0:
        return False
    if d > 0:
        return c[j] > o[j] and c[j] - l[j] >= 0.6 * rng and o[j] - l[j] >= 0.3 * rng
    return c[j] < o[j] and h[j] - c[j] >= 0.6 * rng and h[j] - o[j] >= 0.3 * rng


def displacement(o, h, l, c, atr, j, d, disp_atr=1.0):
    rng = h[j] - l[j]
    body = c[j] - o[j]
    a = atr[j - 1] if j >= 1 and not np.isnan(atr[j - 1]) else atr[j]
    if rng <= 0 or np.isnan(a) or d * body <= 0:
        return False
    return abs(body) >= disp_atr * a and abs(body) >= 0.6 * rng


def pattern(o, h, l, c, j, d):
    """Nom du motif de price action présent sur la bougie j (ou None)."""
    if engulfing(o, h, l, c, j, d):
        return "englobante"
    if pin_bar(o, h, l, c, j, d):
        return "pin bar"
    if rejection(o, h, l, c, j, d):
        return "bougie de rejet"
    return None


# --------------------------------------------------------------------------
# Structure de marché
# --------------------------------------------------------------------------

def structure(df, left=2, right=2, disp_atr=1.0, atr=None):
    """Parcourt les bougies dans l'ordre et retourne pivots, cassures et tendance.

    Retour : {swings, events, trend, last_high, last_low}
    - swings : [{idx, price, kind 'H'/'L', label HH/LH/HL/LL, confirmed}]
    - events : [{idx, dir, type 'BOS'/'CHoCH', mss, level, swing_idx, leg_start, displacement}]
    - trend  : +1 / -1 / 0 d'après la dernière cassure."""
    o, h, l, c, _ = arrays(df)
    n = len(c)
    if atr is None:
        atr = atr_array(df)
    highs, lows = swing_points(df, left, right)
    pending = {}
    for i, p in highs:
        pending.setdefault(i + right, []).append(("H", i, p))
    for i, p in lows:
        pending.setdefault(i + right, []).append(("L", i, p))

    swings, events = [], []
    trend = 0
    ref = {"H": None, "L": None}          # dernier pivot de chaque type (cassé ou non)
    prev_price = {"H": None, "L": None}
    for k in range(n):
        for kind, i, p in pending.get(k, []):
            prev = prev_price[kind]
            if kind == "H":
                label = None if prev is None else ("HH" if p > prev else "LH")
            else:
                label = None if prev is None else ("HL" if p > prev else "LL")
            sw = {"idx": i, "price": p, "kind": kind, "label": label, "confirmed": k, "broken": None}
            swings.append(sw)
            ref[kind] = sw
            prev_price[kind] = p
        for kind, d in (("H", 1), ("L", -1)):
            sw = ref[kind]
            if sw is None or sw["broken"] is not None or sw["confirmed"] > k:
                continue
            if d * (c[k] - sw["price"]) <= 0:
                continue
            sw["broken"] = k
            seg = slice(sw["idx"], k + 1)
            leg_start = sw["idx"] + int(np.argmin(l[seg]) if d > 0 else np.argmax(h[seg]))
            disp = any(displacement(o, h, l, c, atr, j, d, disp_atr) for j in range(leg_start + 1, k + 1))
            typ = "CHoCH" if trend == -d else "BOS"
            events.append({"idx": k, "dir": d, "type": typ, "mss": typ == "CHoCH" and disp,
                           "level": sw["price"], "swing_idx": sw["idx"], "leg_start": leg_start,
                           "displacement": disp})
            trend = d
    last_high = next((s for s in reversed(swings) if s["kind"] == "H"), None)
    last_low = next((s for s in reversed(swings) if s["kind"] == "L"), None)
    return {"swings": swings, "events": events, "trend": trend,
            "last_high": last_high, "last_low": last_low}


# --------------------------------------------------------------------------
# Order Blocks, Breakers, FVG, IFVG
# --------------------------------------------------------------------------

def _first(mask):
    k = int(np.argmax(mask)) if mask.size else 0
    return k if mask.size and mask[k] else None


def order_blocks(df, events):
    """Order Blocks nés des cassures de structure, avec leur suivi.

    Chaque OB : {dir, top, bottom, ob_idx, created, displacement, mss,
    touched (1re bougie revenue dans la zone), invalid (clôture au-delà :
    l'OB devient un breaker de sens opposé)}."""
    o, h, l, c, _ = arrays(df)
    out = []
    for ev in events:
        d, k, s = ev["dir"], ev["idx"], ev["leg_start"]
        b = None
        for j in range(s, max(-1, s - 4), -1):
            if d * (c[j] - o[j]) < 0:
                b = j
                break
        if b is None:
            b = s
        top, bottom = float(h[b]), float(l[b])
        after = slice(k + 1, len(c))
        if d > 0:
            touched = _first(l[after] <= top)
            invalid = _first(c[after] < bottom)
        else:
            touched = _first(h[after] >= bottom)
            invalid = _first(c[after] > top)
        out.append({"dir": d, "top": top, "bottom": bottom, "ob_idx": b, "created": k,
                    "displacement": ev["displacement"], "mss": ev["mss"],
                    "touched": None if touched is None else k + 1 + touched,
                    "invalid": None if invalid is None else k + 1 + invalid})
    return out


def breakers(obs):
    """Breaker Blocks : OB invalidés, de sens opposé, actifs à partir de la clôture d'invalidation."""
    return [{"dir": -ob["dir"], "top": ob["top"], "bottom": ob["bottom"], "created": ob["invalid"],
             "from_ob": ob["created"]} for ob in obs if ob["invalid"] is not None]


def fair_value_gaps(df, atr=None, min_gap_atr=0.1, lookback=None):
    """FVG à 3 bougies avec leur suivi : {dir, top, bottom, created, displacement,
    touched, invalid}. Un FVG invalidé (clôture au-delà de son autre bord)
    devient un IFVG de sens opposé à partir de `invalid`."""
    o, h, l, c, _ = arrays(df)
    if atr is None:
        atr = atr_array(df)
    n = len(c)
    start = 2 if lookback is None else max(2, n - lookback)
    out = []
    for k in range(start, n):
        a = atr[k] if not np.isnan(atr[k]) else 0
        after = slice(k + 1, n)
        if l[k] > h[k - 2] and l[k] - h[k - 2] >= min_gap_atr * a:
            d, bottom, top = 1, float(h[k - 2]), float(l[k])
            touched = _first(l[after] <= top)
            invalid = _first(c[after] < bottom)
        elif h[k] < l[k - 2] and l[k - 2] - h[k] >= min_gap_atr * a:
            d, bottom, top = -1, float(h[k]), float(l[k - 2])
            touched = _first(h[after] >= bottom)
            invalid = _first(c[after] > top)
        else:
            continue
        out.append({"dir": d, "top": top, "bottom": bottom, "created": k,
                    "displacement": displacement(o, h, l, c, atr, k - 1, d),
                    "touched": None if touched is None else k + 1 + touched,
                    "invalid": None if invalid is None else k + 1 + invalid})
    return out


def inverse_fvgs(fvgs):
    return [{"dir": -f["dir"], "top": f["top"], "bottom": f["bottom"], "created": f["invalid"],
             "from_fvg": f["created"]} for f in fvgs if f["invalid"] is not None]


# --------------------------------------------------------------------------
# Liquidité
# --------------------------------------------------------------------------

def liquidity_pools(df, swings, atr_value, eq_tol_atr=0.1):
    """Sommets (BSL) et creux (SSL) confirmés encore non pris à la dernière bougie,
    avec repérage des Equal Highs / Equal Lows.

    Retour : {"BSL": [{price, idx, label}], "SSL": [...]} trié du plus proche
    au plus éloigné du dernier cours."""
    _, h, l, c, _ = arrays(df)
    n = len(c)
    tol = eq_tol_atr * (atr_value or 0)
    pools = {"BSL": [], "SSL": []}
    # Un niveau n'est « pris » que si le prix le dépasse de plus que la tolérance
    # des equal highs/lows : un second sommet égal à un cheveu près ne le prend pas.
    for sw in swings:
        after = slice(sw["confirmed"] + 1, n)
        if sw["kind"] == "H":
            if h[after].size and h[after].max() > sw["price"] + tol:
                continue
            pools["BSL"].append({"price": sw["price"], "idx": sw["idx"], "label": "sommet"})
        else:
            if l[after].size and l[after].min() < sw["price"] - tol:
                continue
            pools["SSL"].append({"price": sw["price"], "idx": sw["idx"], "label": "creux"})
    # Equal highs / lows : niveaux à moins de `tol` regroupés en un seul, à l'extrême.
    for side, label, pick in (("BSL", "equal highs", max), ("SSL", "equal lows", min)):
        merged = []
        for a in sorted(pools[side], key=lambda x: x["price"]):
            if merged and abs(a["price"] - merged[-1]["price"]) <= tol:
                prev = merged[-1]
                merged[-1] = {"price": pick(prev["price"], a["price"]), "idx": max(prev["idx"], a["idx"]),
                              "label": label}
            else:
                merged.append(dict(a))
        pools[side] = merged
    price = c[-1] if n else 0
    pools["BSL"].sort(key=lambda x: x["price"] - price)
    pools["SSL"].sort(key=lambda x: price - x["price"])
    return pools


def find_sweep(df, level, available_from, d):
    """Indice de la bougie qui a pris la liquidité `level` (sweep), ou None.

    d = +1 : sweep de SSL (mèche sous le niveau, clôture au-dessus) → biais haussier.
    d = -1 : sweep de BSL (mèche au-dessus, clôture en dessous) → biais baissier.
    Seule la première bougie qui franchit le niveau compte."""
    _, h, l, c, _ = arrays(df)
    seg = slice(max(0, available_from), len(c))
    cross = (l[seg] < level) if d > 0 else (h[seg] > level)
    j = _first(cross)
    if j is None:
        return None
    j += seg.start
    return j if d * (c[j] - level) > 0 else None


# --------------------------------------------------------------------------
# Premium / Discount, sessions, niveaux de référence
# --------------------------------------------------------------------------

def dealing_range(df, st):
    """Range de référence : dernier sommet et dernier creux confirmés, étendus
    aux extrêmes atteints depuis. Retour {high, low, eq} ou None."""
    hi, lo = st["last_high"], st["last_low"]
    if hi is None or lo is None:
        return None
    _, h, l, _, _ = arrays(df)
    start = min(hi["idx"], lo["idx"])
    top, bottom = float(h[start:].max()), float(l[start:].min())
    if top <= bottom:
        return None
    return {"high": top, "low": bottom, "eq": (top + bottom) / 2}


def zone_position(price, rng):
    """0 = bas du range, 1 = haut. < 0.5 : discount ; > 0.5 : premium."""
    if not rng:
        return None
    return (price - rng["low"]) / (rng["high"] - rng["low"])


@lru_cache(maxsize=200_000)
def session_flags(epoch):
    """Sessions actives à l'instant `epoch`, à l'heure locale (changements d'heure inclus).

    Londres 08:00–16:30 (Europe/London), New York 08:00–17:00 (America/New_York),
    Asie 00:00–08:00 UTC (Tokyo 09:00–17:00, sans changement d'heure)."""
    dt = datetime.fromtimestamp(int(epoch), timezone.utc)
    lo = dt.astimezone(LONDON)
    ny = dt.astimezone(NEW_YORK)
    lh = lo.hour + lo.minute / 60
    nh = ny.hour + ny.minute / 60
    return {"london": 8 <= lh < 16.5, "newyork": 8 <= nh < 17, "asia": 0 <= dt.hour < 8}


def session_name(epoch):
    f = session_flags(epoch)
    if f["london"] and f["newyork"]:
        return "overlap"
    if f["london"]:
        return "london"
    if f["newyork"]:
        return "newyork"
    if f["asia"]:
        return "asia"
    return "off"


SESSION_LABELS = {"overlap": "Chevauchement Londres / New York", "london": "Session de Londres",
                  "newyork": "Session de New York", "asia": "Session asiatique",
                  "off": "Entre deux sessions"}


def previous_sessions(df):
    """Plus haut / plus bas de la dernière session terminée (Asie, Londres, New York).

    Retour {nom: {high, low, end_idx}}. Une session encore en cours est ignorée."""
    _, h, l, _, ep = arrays(df)
    n = len(ep)
    if not n:
        return {}
    flags = [session_flags(e) for e in ep]
    out = {}
    for name in ("asia", "london", "newyork"):
        inside = np.array([f[name] for f in flags])
        j = n - 1
        while j >= 0 and inside[j]:          # session en cours : on la saute
            j -= 1
        while j >= 0 and not inside[j]:
            j -= 1
        if j < 0:
            continue
        end = j
        while j >= 0 and inside[j]:
            j -= 1
        seg = slice(j + 1, end + 1)
        if ep[end] - ep[j + 1] < 3600:        # bribe de session en début d'historique
            continue
        out[name] = {"high": float(h[seg].max()), "low": float(l[seg].min()), "end_idx": end}
    return out
