from datetime import datetime, timezone
import pandas as pd
import numpy as np
from .market_data import DerivMarketData

TIMEFRAMES = {"M5": 300, "M15": 900, "H1": 3600, "H4": 14400}

def summarize(rows):
    df = pd.DataFrame(rows)
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["open", "high", "low", "close"]).sort_values("epoch")
    if len(df) < 50:
        raise RuntimeError("Historique insuffisant pour calculer les indicateurs.")
    close = df["close"]
    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()
    ema200 = close.ewm(span=200, adjust=False).mean()
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    macd_signal = macd.ewm(span=9, adjust=False).mean()
    prev_close = close.shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs()
    ], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/14, adjust=False).mean()

    # Exclude the currently forming candle to reduce unstable readings.
    i = -2
    last = float(close.iloc[i])
    e20, e50, e200 = float(ema20.iloc[i]), float(ema50.iloc[i]), float(ema200.iloc[i])
    if last > e50 > e200:
        trend = "Haussière"
    elif last < e50 < e200:
        trend = "Baissière"
    else:
        trend = "Neutre / mixte"

    # Basic 3-candle FVG candidate, using the last completed candle.
    fvg = "Aucun FVG récent détecté"
    if len(df) >= 4:
        first = df.iloc[-4]
        third = df.iloc[-2]
        if float(third["low"]) > float(first["high"]):
            fvg = f"FVG haussier potentiel {float(first['high']):.2f}–{float(third['low']):.2f}"
        elif float(third["high"]) < float(first["low"]):
            fvg = f"FVG baissier potentiel {float(third['high']):.2f}–{float(first['low']):.2f}"

    # Local structure break heuristic; not a full ICT/SMC implementation.
    previous = df.iloc[-7:-2]
    if last > float(previous["high"].max()):
        structure = "Cassure haussière locale potentielle"
    elif last < float(previous["low"].min()):
        structure = "Cassure baissière locale potentielle"
    else:
        structure = "Pas de cassure locale détectée"

    rv = lambda s: None if pd.isna(s.iloc[i]) else round(float(s.iloc[i]), 2)
    return {
        "price": round(last, 2), "trend": trend, "ema20": round(e20, 2),
        "ema50": round(e50, 2), "ema200": round(e200, 2),
        "rsi14": rv(rsi), "macd": "Haussier" if macd.iloc[i] > macd_signal.iloc[i] else "Baissier",
        "atr14": rv(atr), "structure": structure, "fvg": fvg,
        "last_completed_candle_epoch": int(df["epoch"].iloc[i])
    }

def build_report():
    api = DerivMarketData()
    symbol = api.find_gold_symbol()
    timeframes = {}
    for name, seconds in TIMEFRAMES.items():
        timeframes[name] = summarize(api.candles(symbol, seconds))
    h4, h1 = timeframes["H4"], timeframes["H1"]
    if h4["trend"] == h1["trend"] and h1["trend"] in ("Haussière", "Baissière"):
        bias = h1["trend"]
        conclusion = "Contexte H4/H1 aligné ; attendre une confirmation sur M15/M5."
    else:
        bias = "Mixte / indéterminé"
        conclusion = "Pas de configuration multi-timeframe suffisamment alignée."
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "bias": bias,
        "conclusion": conclusion,
        "timeframes": timeframes,
        "disclaimer": "Analyse indicative, non validée par backtest. Aucun ordre n'est exécuté."
    }
