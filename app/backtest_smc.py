"""Backtest des moteurs ICT / SMC, avec découpage in-sample / validation / out-of-sample.

Étape 1 (coûteuse, faite une fois) : toutes les 15 minutes, comme le workflow
(passage à :01, :16, :31, :46), `smc_strategies.evaluate` ne voit que les
bougies clôturées à cet instant. Les setups sont évalués sans seuil de score ;
le seuil est appliqué à l'étape 2.

Étape 2 (rapide) : simulation des trades.
- Entrée à l'ouverture de la première bougie M5 après `delay` minutes, plus
  spread et glissement (prix d'achat = ask). Si le prix a dépassé `max_entry`,
  le trade est ignoré, comme le message le demandera.
- Suivi M5 : si stop et objectif sont touchés dans la même bougie, le stop est
  retenu (prudent). Clôture au marché après `max_hours`.
- « Seul » : un moteur, une position par marché à la fois.
- « Ensemble » : une seule position au total (tous marchés et moteurs), au plus
  2 pertes par jour (UTC) et perte du jour limitée à 1,5 R (3 % du capital à
  2 % de risque) ; à un instant donné, le setup au meilleur score est pris.

Période : environ 200 jours (limite de l'historique M5 Deriv), découpés en
50 % in-sample (choix des réglages), 25 % validation (contrôle), 25 %
out-of-sample (mesure finale, jamais utilisée pour choisir).

Limite connue : pas d'historique des annonces économiques ; le filtre « news »
du bot en direct n'est pas simulé.

Usage :
    python -m app.backtest_smc                 # tout : moteurs seuls, ensemble, réglages, ancien bot
    python -m app.backtest_smc --no-old        # sans l'ancien bot (plus rapide)
"""
import argparse
import copy
import json
import pickle
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import signals as sig
from . import smc
from . import smc_strategies as S
from .backtest import load_market, run_market, summarize
from .config import ACCOUNT, ALL_MARKETS, SLIPPAGE, SMC, SPREAD, STRATEGY
from .market_data import DerivMarketData

CACHE = Path(".cache")
STEP = 900
CRON_OFFSET = 60
MARKETS = ("XAUUSD", "EURUSD")
SPLITS = (("in-sample", 0.0, 0.5), ("validation", 0.5, 0.75), ("out-of-sample", 0.75, 1.0))


# --------------------------------------------------------------------------
# Étape 1 : évaluation
# --------------------------------------------------------------------------

def evaluate_period(key, frames, begin, params):
    """Liste des setups candidats [(t, setup)] sur toute la période."""
    p = {**SMC, **params, "min_score": {k: 0 for k in SMC["min_score"]}}
    m5_ep = frames["M5"]["epoch"].to_numpy()
    end = int(m5_ep[-1])
    cache, out = {}, []
    t0 = time.time()
    for t in range((begin // STEP + 1) * STEP + CRON_OFFSET, end - 86400, STEP):
        i5 = np.searchsorted(m5_ep, t - 300, side="right")
        if i5 == 0 or m5_ep[i5 - 1] < t - 1200:
            continue                                   # marché fermé
        try:
            r = S.evaluate(key, frames, t, p, cache)
        except RuntimeError:
            continue
        for s in r["setups"]:
            s = {k: v for k, v in s.items() if k not in ("confirmations", "justification", "invalidation")}
            out.append((t, s))
    print(f"  {key} : {len(out)} setups candidats ({time.time() - t0:.0f} s)", flush=True)
    return out


# --------------------------------------------------------------------------
# Étape 2 : simulation
# --------------------------------------------------------------------------

def simulate_trade(setup, t, m5, delay_min, exit_mode, max_hours):
    """Trade simulé (dict) ou None si l'entrée n'est plus valable au moment de l'exécution."""
    key, d = setup["market"], setup["direction"]
    ep = m5["epoch"].to_numpy()
    j = int(np.searchsorted(ep, t + delay_min * 60))
    if j >= len(ep) or ep[j] - t > 3600:
        return None
    cost = SPREAD.get(key, 0) + SLIPPAGE.get(key, 0)
    fill = float(m5["open"].iloc[j]) + d * cost
    if d * (fill - setup["max_entry"]) > 0 or d * (fill - setup["sl"]) <= 0:
        return None
    risk = abs(fill - setup["sl"])
    s = {"sl": setup["sl"], "tp1": setup["tp1"], "tp2": setup["tp2"], "entry": fill, "risk": risk,
         "direction": d, "rr1": d * (setup["tp1"] - fill) / risk, "rr2": d * (setup["tp2"] - fill) / risk,
         "created_epoch": int(ep[j]) - 300, "status": "actif", "exit": exit_mode, "max_hours": max_hours,
         "pip": None, "result_r": None}
    if s["rr1"] <= 0:
        return None
    horizon = s["created_epoch"] + max_hours * 3600
    future = m5.iloc[j:int(np.searchsorted(ep, horizon, side="right"))]
    sig.track(s, future, horizon + 1)
    if s["result_r"] is None:
        return None                                    # fin de l'historique avant l'issue
    cfg = ALL_MARKETS[key]
    usd_per_unit = cfg["contract"]                     # XAUUSD et EURUSD : cotés en USD
    risk_min_usd = 0.01 * usd_per_unit * risk * (2 if exit_mode == "partial" else 1)
    return {
        "market": key, "engine": setup["engine"], "side": setup["side"], "t": t,
        "time": datetime.fromtimestamp(t, timezone.utc).isoformat()[:16],
        "session": setup["session"], "score": setup["score"],
        "entry": fill, "sl": setup["sl"], "tp1": setup["tp1"], "tp2": setup["tp2"],
        "rr1": round(s["rr1"], 2), "r": s["result_r"], "status": s["status"],
        "closed": int(s["closed_epoch"]),
        "risk_min_usd": round(risk_min_usd, 2),
        "tradable_20": risk_min_usd <= ACCOUNT["capital"] * ACCOUNT["max_risk_pct"] / 100 + 1e-9,
    }


def candidates_with_threshold(cands, threshold_shift):
    need = {k: v + threshold_shift for k, v in SMC["min_score"].items()}
    return [(t, s) for t, s in cands if s["score"] >= need[s["session"]]]


def simulate(cands_by_market, m5_by_market, engines, mode, delay_min, exit_mode, max_hours, threshold_shift=0):
    """mode : 'alone' (une position par marché et par moteur) ou 'together' (une seule au total)."""
    events = []
    for key, cands in cands_by_market.items():
        for t, s in candidates_with_threshold(cands, threshold_shift):
            if s["engine"] in engines:
                events.append((t, -s["score"], key, s))
    events.sort(key=lambda e: (e[0], e[1]))
    trades = []
    busy_until = {}                                    # clé de blocage -> fin du trade
    day_r = {}
    for t, _neg, key, s in events:
        block = "all" if mode == "together" else (key, s["engine"])
        if busy_until.get(block, 0) > t:
            continue
        if mode == "together":
            day = t // 86400
            rs = day_r.get(day, [])
            if sum(1 for x in rs if x < 0) >= ACCOUNT["max_losses_per_day"] or sum(rs) <= -1.5:
                continue
        tr = simulate_trade(s, t, m5_by_market[key], delay_min, exit_mode, max_hours)
        if tr is None:
            continue
        trades.append(tr)
        busy_until[block] = tr["closed"]
        if mode == "together":
            day_r.setdefault(tr["closed"] // 86400, []).append(tr["r"])
    return trades


# --------------------------------------------------------------------------
# Mesures
# --------------------------------------------------------------------------

def bounds(begin, end):
    return {name: (begin + a * (end - begin), begin + b * (end - begin)) for name, a, b in SPLITS}


def stats(trades):
    s = summarize(trades)
    if s["trades"]:
        s["avg_r"] = s["expectancy_r"]
        tr20 = [t for t in trades if t["tradable_20"]]
        s["tradable_20usd"] = {"trades": len(tr20),
                               "pnl_usd_at_min_lot": round(sum(t["r"] * t["risk_min_usd"] for t in tr20), 2)}
        s["median_risk_min_usd"] = round(float(np.median([t["risk_min_usd"] for t in trades])), 2)
        s.pop("by_status", None)
    return s


def full_report(trades, splits):
    rep = {"all": stats(trades)}
    for name, (a, b) in splits.items():
        part = [t for t in trades if a <= t["t"] < b]
        rep[name] = stats(part)
        rep[name + "_by_market"] = {m: stats([t for t in part if t["market"] == m]) for m in MARKETS}
    rep["by_market"] = {m: stats([t for t in trades if t["market"] == m]) for m in MARKETS}
    rep["by_session"] = {k: stats([t for t in trades if t["session"] == k])
                         for k in ("overlap", "london", "newyork", "asia", "off")}
    rep["by_engine"] = {k: stats([t for t in trades if t["engine"] == k]) for k in S.ENGINES}
    return rep


def line(name, s):
    if not s.get("trades"):
        return f"  {name:28} aucun trade"
    pf = s["profit_factor"] if s["profit_factor"] is not None else "∞"
    return (f"  {name:28} {s['trades']:4d} trades  réussite {s['win_rate']:3d} %  "
            f"total {s['total_r']:+6.1f} R  moy. {s['expectancy_r']:+.2f} R  PF {pf}  "
            f"DD max {s['max_drawdown_r']:.1f} R  série perdante {s['worst_losing_streak']}")


# --------------------------------------------------------------------------
# Programme
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Backtest ICT / SMC")
    ap.add_argument("--days", type=int, default=200)
    ap.add_argument("--delay", type=int, default=5, help="minutes entre le passage du bot et l'entrée")
    ap.add_argument("--no-old", action="store_true", help="ne pas rejouer l'ancien bot")
    ap.add_argument("--reuse", action="store_true", help="réutiliser les setups déjà évalués")
    args = ap.parse_args()

    api = DerivMarketData()
    data = {k: load_market(api, k, args.days) for k in MARKETS}
    m5 = {k: data[k][1]["M5"] for k in MARKETS}
    begin = max(int(data[k][1]["M5"]["epoch"].iloc[0]) for k in MARKETS) + 2 * 86400
    end = min(int(data[k][1]["M5"]["epoch"].iloc[-1]) for k in MARKETS)
    splits = bounds(begin, end)
    print("Périodes :")
    for name, (a, b) in splits.items():
        print(f"  {name:14} {datetime.fromtimestamp(a, timezone.utc):%Y-%m-%d} → "
              f"{datetime.fromtimestamp(b, timezone.utc):%Y-%m-%d}")

    pk = CACHE / "smc_candidates.pkl"
    if args.reuse and pk.exists():
        cands = pickle.loads(pk.read_bytes())
    else:
        print("Évaluation des setups (bougies clôturées uniquement)…")
        cands = {k: evaluate_period(k, data[k][1], begin, {}) for k in MARKETS}
        CACHE.mkdir(exist_ok=True)
        pk.write_bytes(pickle.dumps(cands))

    out = {"created_at": datetime.now(timezone.utc).isoformat(), "delay_min": args.delay,
           "spread": SPREAD, "slippage": SLIPPAGE,
           "periods": {k: [datetime.fromtimestamp(a, timezone.utc).date().isoformat(),
                           datetime.fromtimestamp(b, timezone.utc).date().isoformat()]
                       for k, (a, b) in splits.items()}}

    # 1) Choix des réglages sur l'in-sample uniquement.
    grid = [(shift, ex) for shift in (-10, 0, 10, 20) for ex in ("tp2", "partial", "tp1")]
    a, b = splits["in-sample"]
    print("\nRéglages (in-sample uniquement, moteurs ensemble) :")
    ranking = []
    for shift, ex in grid:
        tr = simulate(cands, m5, set(S.ENGINES), "together", args.delay, ex, SMC["max_hours"], shift)
        ins = stats([t for t in tr if a <= t["t"] < b])
        val = stats([t for t in tr if splits["validation"][0] <= t["t"] < splits["validation"][1]])
        ranking.append({"score_shift": shift, "exit": ex, "in_sample": ins, "validation": val})
        print(line(f"seuil {shift:+d}, sortie {ex}", ins), "| validation :",
              f"{val.get('total_r', 0):+.1f} R sur {val.get('trades', 0)}")
    # Critère : total R in-sample, à condition d'au moins 20 trades.
    eligible = [r for r in ranking if r["in_sample"].get("trades", 0) >= 20] or ranking
    best = max(eligible, key=lambda r: r["in_sample"].get("total_r", -1e9))
    shift, ex = best["score_shift"], best["exit"]
    print(f"Retenu sur l'in-sample : seuil {shift:+d}, sortie {ex}")
    out["grid"] = ranking
    out["chosen"] = {"score_shift": shift, "exit": ex}

    # 2) Moteurs seuls et ensemble, avec les réglages retenus.
    out["engines"] = {}
    for name in S.ENGINES:
        tr = simulate(cands, m5, {name}, "alone", args.delay, ex, SMC["max_hours"], shift)
        out["engines"][name] = full_report(tr, splits)
    tr_all = simulate(cands, m5, set(S.ENGINES), "together", args.delay, ex, SMC["max_hours"], shift)
    out["together"] = full_report(tr_all, splits)
    out["together_trades"] = tr_all

    print("\n=== Résultats (réglages retenus) ===")
    for name, rep in [*out["engines"].items(), ("ENSEMBLE", out["together"])]:
        print(f"{S.ENGINE_LABELS.get(name, name)}")
        for part in ("in-sample", "validation", "out-of-sample"):
            print(line(part, rep[part]))
            for m in MARKETS:
                print(line(f"  {m}", rep[part + "_by_market"][m]))
    print("\nEnsemble, par session (toute la période) :")
    for k, s in out["together"]["by_session"].items():
        print(line(k, s))
    t20 = out["together"]["all"].get("tradable_20usd")
    print(f"\nTrades tradables avec {ACCOUNT['capital']:g} $ (risque au lot minimum <= "
          f"{ACCOUNT['capital'] * ACCOUNT['max_risk_pct'] / 100:.2f} $) : {t20}")

    # 3) Ancien bot, mêmes périodes.
    if not args.no_old:
        print("\nAncien bot (règles actuelles de main) sur les mêmes données…")
        old = []
        for k in MARKETS:
            info, frames, _b = data[k]
            trades, _ = run_market(k, info, frames, begin, STRATEGY, delay_min=10)
            for t in trades:
                t["t"] = t["epoch"]
                t["session"] = smc.session_name(t["epoch"])
                t["engine"] = "ancien"
                pip_val = ALL_MARKETS[k]["contract"]
                t["risk_min_usd"] = round(0.02 * pip_val * t["risk"], 2)   # sortie partielle : 2 x 0.01
                t["tradable_20"] = t["risk_min_usd"] <= ACCOUNT["capital"] * ACCOUNT["max_risk_pct"] / 100 + 1e-9
            old += trades
        out["old_bot"] = full_report(old, splits)
        for part in ("in-sample", "validation", "out-of-sample"):
            print(line(f"ancien bot {part}", out["old_bot"][part]))

    path = CACHE / "smc_backtest.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float))
    print(f"\nDétail complet : {path}")


if __name__ == "__main__":
    main()
