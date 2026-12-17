"""Backtest : rejoue le bot sur l'historique Deriv avec exactement le même code.

Toutes les 15 minutes de la période (comme le workflow), l'analyse est refaite
sur les seules bougies clôturées à cet instant, puis `signals.detect` décide
d'un signal. L'entrée est simulée avec un retard (notification GitHub Actions
+ temps de passer l'ordre) et un spread ; si le prix a alors dépassé
`max_entry`, le signal est ignoré, comme le message le demande. Le résultat est
suivi avec `signals.track` sur les bougies M5 suivantes.

Usage :
    python -m app.backtest                      # 180 jours, règles actuelles
    python -m app.backtest --days 180 --compare # compare plusieurs versions
"""
import argparse
import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import signals as sig
from .analysis import analyze_frames, decimals_for, to_frame
from .config import ALL_MARKETS, MARKETS, STRATEGY, TIMEFRAMES
from .market_data import DerivMarketData

CACHE = Path(".cache")
OUT = Path("docs/data/backtest.json")
STEP = 900               # une analyse toutes les 15 minutes
CRON_OFFSET = 7 * 60     # le workflow tourne à :07, :22, :37, :52
# Spread moyen estimé sur Deriv MT5 (à ajuster) : payé une fois à l'entrée.
SPREAD = {"XAUUSD": 0.35, "EURUSD": 0.00012, "GBPUSD": 0.00016, "USDJPY": 0.016,
          "GBPJPY": 0.03, "EURJPY": 0.022, "AUDUSD": 0.00015, "USDCAD": 0.0002, "USDCHF": 0.00018}
# Historique demandé par le bot en direct (Deriv limite le D1 à environ un an).
LIVE_TAIL = {"D1": 260, "H4": 1000, "H1": 1000, "M15": 1000, "M5": 1000}

# Versions comparées avec --compare. Chacune modifie les règles actuelles.
VARIANTS = {
    "actuelle": {},
    "+ retournement": {"reversal_enabled": True},
    "+ range": {"range_enabled": True},
    "+ cassure (H4 libre)": {"breakout_enabled": True, "breakout_min_h4": 0},
    "+ scalping": {"scalp_enabled": True},
    "+ scalping (H1 aligné)": {"scalp_enabled": True, "scalp_min_h1": 15},
    "+ scalping (TP 1/2 R)": {"scalp_enabled": True, "scalp_tp1_rr": 1.0, "scalp_tp2_rr": 2.0, "scalp_min_rr": 0.8},
    "+ cassure": {"breakout_enabled": True},
    "+ cassure (48 h)": {"breakout_enabled": True, "breakout_lookback": 48},
    "biais faible accepté": {"min_strength": 1},
    "zone sur 6 bougies": {"zone_lookback": 6},
    "tendance forte : rejet ou BOS M5": {"confirmation_strong": "strict"},
    "tendance forte : bougie simple ou BOS M5": {"confirmation_strong": "candle"},
    "tendance forte : souple + zone sur 6 bougies": {"confirmation_strong": "strict", "zone_lookback": 6},
    "fermeture après 24 h": {"max_hours": 24},
    "fermeture après 48 h": {"max_hours": 48},
    "fermeture après 120 h": {"max_hours": 120},
    "fermeture après 240 h": {"max_hours": 240},
    "tout fermer au TP1": {"exit": "tp1"},
    "sortie partielle : 50 % au TP1, reste au TP2": {"exit": "partial"},
    "TP2 à 5 R": {"tp2_rr": 5.0},
    "petits gains or : SL 4 $, TP 4 $": {"scalp_enabled": True, "scalp_markets": ["XAUUSD"], "scalp_fixed_sl": 4, "scalp_fixed_tp": 4, "scalp_min_rr": 0.5, "exit": "tp1", "scalp_max_hours": 4},
    "petits gains or : SL 5 $, TP 3 $": {"scalp_enabled": True, "scalp_markets": ["XAUUSD"], "scalp_fixed_sl": 5, "scalp_fixed_tp": 3, "scalp_min_rr": 0.5, "exit": "tp1", "scalp_max_hours": 4},
    "petits gains or : SL 3 $, TP 5 $": {"scalp_enabled": True, "scalp_markets": ["XAUUSD"], "scalp_fixed_sl": 3, "scalp_fixed_tp": 5, "scalp_min_rr": 0.5, "exit": "tp1", "scalp_max_hours": 4},
    "petits gains or : SL 10 $, TP 5 $": {"scalp_enabled": True, "scalp_markets": ["XAUUSD"], "scalp_fixed_sl": 10, "scalp_fixed_tp": 5, "scalp_min_rr": 0.5, "exit": "tp1", "scalp_max_hours": 4},
    # RSI (17/12/2026) : versions fixées avant de voir les résultats.
    "+ RSI H1 30/70": {"rsi_enabled": True},
    "+ RSI H1 30/70 (H4 aligné)": {"rsi_enabled": True, "rsi_min_h4": 15},
    "+ RSI H1 40/60 (H4 aligné)": {"rsi_enabled": True, "rsi_low": 40, "rsi_min_h4": 15},
    "+ RSI M15 30/70": {"rsi_enabled": True, "rsi_tf": "M15"},
    "+ RSI M15 30/70 (H4 aligné)": {"rsi_enabled": True, "rsi_tf": "M15", "rsi_min_h4": 15},
    "+ RSI M15 40/60 (H4 aligné)": {"rsi_enabled": True, "rsi_tf": "M15", "rsi_low": 40, "rsi_min_h4": 15},
    "anciennes règles (v1)": {"confirmation": "candle", "min_rr": 1.2, "tp1_rr_min": 1.5},
}


# --------------------------------------------------------------------------
# Données
# --------------------------------------------------------------------------

def download(api, symbol, granularity, start):
    """Bougies de `start` à maintenant, par pages successives vers le passé."""
    path = CACHE / f"{symbol}_{granularity}.json"
    rows = []
    if path.exists():
        cached = json.loads(path.read_text())
        # Le cache est réutilisé s'il couvre le début et date de moins de 6 h.
        if cached["start"] <= start and time.time() - cached["saved"] < 6 * 3600:
            return to_frame(cached["rows"])
    end = "latest"
    while True:
        data = api._request({"ticks_history": symbol, "count": 5000, "end": end,
                             "style": "candles", "granularity": granularity}, "candles")
        page = [c for c in data.get("candles", []) if isinstance(c, dict)]
        if not page:
            break
        first = min(int(c["epoch"]) for c in page)
        if rows and first >= int(rows[0]["epoch"]):
            break  # plus d'historique disponible (le D1 Deriv s'arrête à environ un an)
        rows = page + rows
        if first <= start:
            break
        end = first - 1
    CACHE.mkdir(exist_ok=True)
    path.write_text(json.dumps({"start": start, "saved": time.time(), "rows": rows}))
    return to_frame(rows)


def load_market(api, key, days):
    resolved = api.resolve_markets({key: ALL_MARKETS[key]})[key]
    if "error" in resolved:
        raise RuntimeError(resolved["error"])
    now = int(time.time())
    begin = now - days * 86400
    frames = {}
    for tf, (seconds, _) in TIMEFRAMES.items():
        # Assez de bougies avant le début pour que les indicateurs soient chauds.
        warmup = int(LIVE_TAIL[tf] * seconds * 7 / 5) + 10 * 86400
        frames[tf] = download(api, resolved["symbol"], seconds, begin - warmup)
    return resolved, frames, begin


# --------------------------------------------------------------------------
# Simulation
# --------------------------------------------------------------------------

def run_market(key, info, frames, begin, params, delay_min=10, log=False, memo=None):
    decimals = decimals_for(info.get("pip_size"))
    epochs = {tf: frames[tf]["epoch"].to_numpy() for tf in TIMEFRAMES}
    m5 = frames["M5"]
    m5_ep, m5_open = epochs["M5"], m5["open"].to_numpy()
    last_epoch = int(m5_ep[-1])
    start = (begin // STEP + 1) * STEP + CRON_OFFSET
    spread = SPREAD.get(key, 0)
    cache = memo if memo is not None else {}
    trades = []
    history = []  # signaux simulés (résultat déjà connu), du plus récent au plus ancien
    skipped_late = 0

    saved = dict(STRATEGY)
    STRATEGY.update(params)
    try:
        for t in range(start, last_epoch - 3 * 86400, STEP):
            # Marché fermé : pas de bougie M5 clôturée dans les 15 dernières minutes.
            i5 = np.searchsorted(m5_ep, t - 300, side="right")
            if i5 == 0 or m5_ep[i5 - 1] < t - 1200:
                continue
            view = {}
            for tf, (seconds, _) in TIMEFRAMES.items():
                n = np.searchsorted(epochs[tf], t - seconds, side="right")  # bougies clôturées
                view[tf] = frames[tf].iloc[max(0, n - LIVE_TAIL[tf]):n]
            try:
                m = analyze_frames(key, view, decimals, t, True, cache=cache, chart=False)
            except RuntimeError:
                continue
            # Vue à l'instant t : un signal dont la clôture est future est encore ouvert.
            view_signals = [{**s, "status": "actif", "closed_epoch": None} if s["closed_epoch"] > t else s
                            for s in history[:20]]
            new, _status = sig.detect(m, t, view_signals, params=STRATEGY)
            if not new:
                continue

            # Entrée réelle : ouverture de la bougie M5 après le retard, plus le spread.
            fill_t = t + delay_min * 60
            j = np.searchsorted(m5_ep, fill_t)
            if j >= len(m5_ep):
                break
            d = new["direction"]
            fill = float(m5_open[j]) + d * spread
            if d * (fill - new["max_entry"]) > 0 or d * (fill - new["sl"]) <= 0:
                skipped_late += 1
                continue
            s = copy.deepcopy(new)
            s["created_epoch"] = int(m5_ep[j]) - 300  # suivi à partir de la bougie d'entrée
            s["entry"] = fill
            s["risk"] = abs(fill - s["sl"])
            s["rr1"] = round(d * (s["tp1"] - fill) / s["risk"], 2)
            s["rr2"] = round(d * (s["tp2"] - fill) / s["risk"], 2)
            horizon = s["created_epoch"] + s.get("max_hours", sig.TRACK_MAX_HOURS) * 3600
            future = m5.iloc[j:np.searchsorted(m5_ep, horizon, side="right")]
            sig.track(s, future, horizon + 1)
            if s["result_r"] is None:
                break
            trades.append({
                "market": key, "side": s["side"], "time": s["created_at"], "epoch": t,
                "hour": datetime.fromtimestamp(t, timezone.utc).hour,
                "entry": round(fill, decimals), "sl": s["sl"], "tp1": s["tp1"], "tp2": s["tp2"],
                "rr1": s["rr1"], "status": s["status"], "r": s["result_r"],
                "risk": round(s["risk"], decimals), "bias": s["bias"],
                "confirmation": s["confirmation"], "kind": s.get("kind", "tendance"),
            })
            if log:
                print(f"  {s['created_at'][:16]} {key} {s['side']:5} {s['status']:8} {s['result_r']:+.2f} R")
            history.insert(0, s)
    finally:
        STRATEGY.clear()
        STRATEGY.update(saved)
    return trades, skipped_late


def summarize(trades):
    if not trades:
        return {"trades": 0}
    r = np.array([t["r"] for t in trades])
    equity = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0], equity]))[1:]
    streak = worst = 0
    for x in r:
        streak = streak + 1 if x < 0 else 0
        worst = max(worst, streak)
    gains, losses = r[r > 0].sum(), -r[r < 0].sum()
    return {
        "trades": len(r),
        "win_rate": round(100 * (r > 0).mean()),
        "total_r": round(float(r.sum()), 1),
        "expectancy_r": round(float(r.mean()), 2),
        "profit_factor": round(float(gains / losses), 2) if losses else None,
        "max_drawdown_r": round(float((peak - equity).max()), 1),
        "worst_losing_streak": worst,
        "by_status": {k: int(v) for k, v in pd.Series([t["status"] for t in trades]).value_counts().items()},
    }


# Grille de réglages testée par le walk-forward.
WF_GRID = {
    "confirmation": ["candle", "strict", "strict_m15"],
    "tp1_rr_min": [1.5, 2.0],
    "max_sl_atr": [None, 2.5],
    "max_losses_per_day": [None, 2],
}


def _grid():
    import itertools
    keys = list(WF_GRID)
    for values in itertools.product(*(WF_GRID[k] for k in keys)):
        combo = dict(zip(keys, values))
        combo["min_rr"] = 1.5 if combo["tp1_rr_min"] >= 2 else 1.2
        yield combo


def _label(c):
    return (f"{c['confirmation']}, TP1≥{c['tp1_rr_min']}R, SL max {c['max_sl_atr'] or '∞'} ATR, "
            f"pertes/jour {c['max_losses_per_day'] or '∞'}")


def walk_forward(data, delay_min=10, train_days=120, test_days=30):
    """Choisit les réglages sur `train_days`, les applique au mois suivant, et recommence.

    Chaque version est simulée une fois sur toute la période ; les plis ne font
    que découper ses trades par date (même résultat qu'une simulation par pli)."""
    memos = {k: {} for k in data}
    combos = list(_grid())
    runs = []
    for c in combos:
        trades = []
        for key, (info, frames, begin) in data.items():
            trades += run_market(key, info, frames, begin, {**STRATEGY, **c}, delay_min, False, memos[key])[0]
        runs.append((c, trades))
        print(f"  {_label(c)} : {summarize(trades).get('total_r', 0):+.1f} R", flush=True)
    baseline = next(t for c, t in runs if all(STRATEGY.get(k) == v for k, v in c.items()))

    begin = min(v[2] for v in data.values())
    end = max(t["epoch"] for _, tt in runs for t in tt)
    folds, oos, oos_base = [], [], []
    start = begin + train_days * 86400
    while start < end:
        stop = start + test_days * 86400
        in_train = lambda t: start - train_days * 86400 <= t["epoch"] < start
        in_test = lambda t: start <= t["epoch"] < stop
        best_c, best_tr = max(runs, key=lambda ct: sum(t["r"] for t in ct[1] if in_train(t)))
        test = [t for t in best_tr if in_test(t)]
        base = [t for t in baseline if in_test(t)]
        folds.append({
            "test_start": datetime.fromtimestamp(start, timezone.utc).date().isoformat(),
            "chosen": _label(best_c),
            "train_r": round(sum(t["r"] for t in best_tr if in_train(t)), 1),
            "test_r": round(sum(t["r"] for t in test), 1), "test_trades": len(test),
            "current_rules_test_r": round(sum(t["r"] for t in base), 1),
        })
        oos += test
        oos_base += base
        start = stop
    return {"folds": folds, "walk_forward": summarize(oos), "current_rules": summarize(oos_base),
            "versions": [{"rules": _label(c), **{k: v for k, v in summarize(t).items() if k != "by_status"}}
                         for c, t in runs]}


def main():
    ap = argparse.ArgumentParser(description="Backtest des signaux du bot")
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--delay", type=int, default=10, help="retard d'exécution en minutes")
    ap.add_argument("--compare", action="store_true", help="compare les versions de VARIANTS")
    ap.add_argument("--variant", action="append", default=[], help="nom d'une version à tester")
    ap.add_argument("--markets", default=",".join(MARKETS))
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--save", action="store_true", help="publie le résultat pour le dashboard")
    ap.add_argument("--walk-forward", action="store_true",
                    help="choisit les réglages sur 4 mois, teste le mois suivant, et recommence")
    args = ap.parse_args()

    api = DerivMarketData()
    data = {k: load_market(api, k, args.days) for k in args.markets.split(",")}
    if args.walk_forward:
        res = walk_forward(data, args.delay)
        print("\n=== Walk-forward (mois jamais vus lors du choix des réglages) ===")
        for f in res["folds"]:
            print(f"  à partir du {f['test_start']} : choisi [{f['chosen']}] "
                  f"→ {f['test_r']:+.1f} R sur {f['test_trades']} trades "
                  f"(règles actuelles : {f['current_rules_test_r']:+.1f} R)")
        print(f"  walk-forward : {json.dumps({k: v for k, v in res['walk_forward'].items() if k != 'by_status'})}")
        print(f"  règles actuelles, mêmes mois : {json.dumps({k: v for k, v in res['current_rules'].items() if k != 'by_status'})}")
        Path(".cache").mkdir(exist_ok=True)
        Path(".cache/walk_forward.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
        return
    names = list(VARIANTS) if args.compare else (args.variant or ["actuelle"])

    memos = {key: {} for key in data}  # analyses par UT partagées entre les versions
    results = {}
    for name in names:
        params = {**STRATEGY, **VARIANTS[name]}
        per_market, all_trades, late = {}, [], 0
        t0 = time.time()
        for key, (info, frames, begin) in data.items():
            trades, skipped = run_market(key, info, frames, begin, params, args.delay, args.log, memos[key])
            per_market[key] = summarize(trades)
            all_trades += trades
            late += skipped
        results[name] = {"all": summarize(all_trades), "markets": per_market,
                         "skipped_late": late, "trades": all_trades}
        a = results[name]["all"]
        print(f"\n=== {name} ({time.time() - t0:.0f} s) ===")
        print(f"  tous : {json.dumps({k: v for k, v in a.items() if k != 'by_status'}, ensure_ascii=False)}")
        for key, s in per_market.items():
            print(f"  {key} : {json.dumps({k: v for k, v in s.items() if k != 'by_status'}, ensure_ascii=False)}")
        print(f"  ignorés car prix déjà trop loin à l'exécution : {late}")

    if args.save:
        name = names[0]
        res = results[name]
        OUT.write_text(json.dumps({
            "created_at": datetime.now(timezone.utc).isoformat(),
            "days": args.days, "delay_min": args.delay, "spread": SPREAD,
            "variant": name, "rules": {k: v for k, v in {**STRATEGY, **VARIANTS[name]}.items()},
            "all": res["all"], "markets": res["markets"],
            "trades": res["trades"][-300:],
        }, ensure_ascii=False, indent=1))
        print(f"\nRésultat publié dans {OUT}")


if __name__ == "__main__":
    main()
