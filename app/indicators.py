"""Indicateurs techniques et outils de structure de marché (sans dépendance externe)."""
import numpy as np
import pandas as pd


def ema(series, span):
    return series.ewm(span=span, adjust=False).mean()


def wilder(series, period):
    return series.ewm(alpha=1 / period, adjust=False).mean()


def rsi(close, period=14):
    delta = close.diff()
    gain = wilder(delta.clip(lower=0), period)
    loss = wilder(-delta.clip(upper=0), period)
    out = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    out[(loss == 0) & (gain > 0)] = 100.0
    return out


def macd(close, fast=12, slow=26, signal=9):
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def true_range(df):
    prev_close = df["close"].shift(1)
    return pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)


def atr(df, period=14):
    return wilder(true_range(df), period)


def adx(df, period=14):
    """ADX de Wilder, avec +DI et -DI."""
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    atr_ = wilder(true_range(df), period)
    plus_di = 100 * wilder(plus_dm, period) / atr_
    minus_di = 100 * wilder(minus_dm, period) / atr_
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return wilder(dx, period), plus_di, minus_di


def swing_points(df, left=3, right=3):
    """Pivots confirmés : un sommet (creux) plus haut (bas) que `left` bougies
    avant et au moins aussi haut (bas) que `right` bougies après."""
    h = df["high"].to_numpy(dtype=float)
    lo = df["low"].to_numpy(dtype=float)
    width = left + right + 1
    if len(h) < width:
        return [], []
    wh = np.lib.stride_tricks.sliding_window_view(h, width)
    wl = np.lib.stride_tricks.sliding_window_view(lo, width)
    ch, cl = wh[:, left], wl[:, left]
    is_high = (ch >= wh[:, left + 1:].max(axis=1)) & (wh[:, :left] < ch[:, None]).all(axis=1)
    is_low = (cl <= wl[:, left + 1:].min(axis=1)) & (wl[:, :left] > cl[:, None]).all(axis=1)
    highs = [(int(k + left), float(ch[k])) for k in np.flatnonzero(is_high)]
    lows = [(int(k + left), float(cl[k])) for k in np.flatnonzero(is_low)]
    return highs, lows


def market_structure(highs, lows, close):
    """Structure à partir des deux derniers sommets et creux confirmés.

    Retourne un score de -1 à +1, un libellé et l'éventuel événement
    (BOS = continuation, CHoCH = changement de caractère)."""
    if len(highs) < 2 or len(lows) < 2:
        return {"score": 0.0, "label": "Structure insuffisante", "event": None,
                "swing_high": highs[-1][1] if highs else None,
                "swing_low": lows[-1][1] if lows else None}

    hh = highs[-1][1] > highs[-2][1]
    hl = lows[-1][1] > lows[-2][1]
    if hh and hl:
        base, label = 1.0, "Haussière (sommets et creux ascendants)"
    elif not hh and not hl:
        base, label = -1.0, "Baissière (sommets et creux descendants)"
    else:
        base, label = 0.0, "Range / transition"

    last_high, last_low = highs[-1][1], lows[-1][1]
    event, score = None, base
    if close > last_high:
        event = "BOS haussier" if base >= 0 else "CHoCH haussier"
        score = 1.0 if base >= 0 else 0.5
    elif close < last_low:
        event = "BOS baissier" if base <= 0 else "CHoCH baissier"
        score = -1.0 if base <= 0 else -0.5

    return {"score": score, "label": label, "event": event,
            "swing_high": last_high, "swing_low": last_low}


def find_fvgs(df, atr_value, lookback=80, min_atr_ratio=0.1):
    """Fair Value Gaps à 3 bougies encore non comblés.

    Un FVG haussier existe quand le bas de la bougie 3 est au-dessus du haut de
    la bougie 1. Il est comblé quand un prix ultérieur revient sous son bas ;
    il est « mitigé » quand le prix y est entré sans le traverser."""
    h = df["high"].to_numpy()
    lo = df["low"].to_numpy()
    ep = df["epoch"].to_numpy()
    n = len(df)
    out = []
    for k in range(max(2, n - lookback), n):
        a = k - 2
        later_lows, later_highs = lo[k + 1:], h[k + 1:]
        if lo[k] > h[a]:
            kind, bottom, top = "haussier", float(h[a]), float(lo[k])
            if later_lows.size and later_lows.min() <= bottom:
                continue
            mitigated = bool(later_lows.size and later_lows.min() < top)
        elif h[k] < lo[a]:
            kind, bottom, top = "baissier", float(h[k]), float(lo[a])
            if later_highs.size and later_highs.max() >= top:
                continue
            mitigated = bool(later_highs.size and later_highs.max() > bottom)
        else:
            continue
        if atr_value and (top - bottom) < min_atr_ratio * atr_value:
            continue
        out.append({"type": kind, "bottom": bottom, "top": top,
                    "mitigated": mitigated, "epoch": int(ep[k - 1])})
    return out
