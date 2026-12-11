"""Bilan de qualité d'un backtest avec la skill « backtest-expert ».

La skill (.claude/skills/backtest-expert, dépôt tradermonty/claude-trading-skills,
licence MIT) note un backtest sur 5 axes : nombre de trades, espérance, risque,
robustesse, réalisme d'exécution. Son verdict (`decision`) fait foi : il refuse
par exemple tout backtest de moins de 5 ans, quelle que soit la note.

Ce module traduit nos résultats en R vers ses entrées en % du compte, puis ajoute
ce que la skill ne voit pas : la part des trades réellement prenables avec le
compte de référence (lot minimum Deriv, voir app/risk.py).

N'exécute aucun ordre et ne change aucune règle de signal.

    python -m app.backtest_review                 # docs/data/backtest.json
    python -m app.backtest_review --live          # signaux réels clôturés (signals.json)
    python -m app.backtest_review --save          # ajoute le bilan à backtest.json
"""
import argparse
import importlib.util
import json
from pathlib import Path

from .config import ACCOUNT, STRATEGY
from .risk import position

ROOT = Path(__file__).resolve().parent.parent
EVALUATOR = ROOT / ".claude/skills/backtest-expert/scripts/evaluate_backtest.py"
BACKTEST = ROOT / "docs/data/backtest.json"
SIGNALS = ROOT / "docs/data/signals.json"

# Réglages de STRATEGY choisis d'après des backtests (chacun est un degré de liberté
# de plus, donc un risque de sur-optimisation). Les poids du score ne sont pas comptés.
TUNED_PARAMETERS = ("min_strength", "confirmation", "zone_lookback", "min_rr", "sl_atr_min",
                    "tp1_rr_min", "tp2_rr", "cooldown_min", "max_hours", "max_losses_per_day")

DECISIONS = {
    "DEPLOY": "utilisable",
    "REFINE": "à retravailler",
    "ABANDON": "à abandonner",
    "REJECT": "rejeté (espérance nulle ou négative)",
    "RISK_LIMIT_EXCEEDED": "drawdown au-delà de la limite",
    "VALIDATION_REQUIRED": "validation supplémentaire nécessaire",
    "NOT_EVALUABLE": "pas assez de trades pour juger (moins de 30)",
}
REASONS = {
    "small_sample": "moins de 30 trades",
    "negative_expectancy": "espérance négative",
    "zero_expectancy": "espérance nulle",
    "excessive_drawdown": "drawdown de 50 % ou plus",
    "risk_limit_exceeded": "drawdown au-delà de la limite choisie",
    "no_slippage_test": "coûts d'exécution non testés",
    "short_test_period": "période testée inférieure à 5 ans",
    "too_good": "résultat trop beau (plus de 90 % de gains et drawdown sous 5 %) : vérifier les données",
    "profit_factor_overflow": "profit factor incalculable",
}


def load_evaluator():
    spec = importlib.util.spec_from_file_location("evaluate_backtest", EVALUATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metrics(r_values, risk_pct):
    """Entrées de la skill à partir des résultats en R, à risque fixe de `risk_pct` % par trade.

    Le drawdown est la plus forte baisse de la somme des R (sans intérêts composés),
    convertie en % du capital de départ."""
    wins = [r for r in r_values if r > 0]
    losses = [-r for r in r_values if r <= 0]
    equity = peak = drawdown = 0.0
    for r in r_values:
        equity += r
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    n = len(r_values)
    return {
        "total_trades": n,
        "win_rate": 100 * len(wins) / n if n else 0.0,
        "avg_win_pct": risk_pct * sum(wins) / len(wins) if wins else 0.0,
        "avg_loss_pct": risk_pct * sum(losses) / len(losses) if losses else 0.0,
        "max_drawdown_pct": min(100.0, risk_pct * drawdown),
    }


def budget_share(trades, account=None, exit_mode=None):
    """Combien de trades auraient tenu dans le budget de risque du compte au plus petit lot
    possible avec la sortie des signaux (partielle : 2 x 0.01 lot)."""
    exit_mode = exit_mode or STRATEGY.get("exit", "partial")
    checked = ok = 0
    for t in trades:
        if t.get("entry") is None or t.get("sl") is None:
            continue
        try:
            p = position(t["market"], t["entry"], t["sl"], exit_mode=exit_mode, account=account)
        except (KeyError, ValueError):
            continue  # paire croisée sans cours de conversion : non comptée
        checked += 1
        ok += p["tradable"]
    return {"checked": checked, "tradable": ok}


def review(trades, days, slippage_tested, account=None, max_dd_pct=50.0):
    acc = {**ACCOUNT, **(account or {})}
    r_values = [t["r"] for t in trades]
    m = metrics(r_values, acc["risk_pct"])
    try:
        result = load_evaluator().evaluate(
            **m, years_tested=int(days // 365), num_parameters=len(TUNED_PARAMETERS),
            slippage_tested=slippage_tested, max_acceptable_drawdown_pct=max_dd_pct)
    except ValueError as exc:
        result = {"decision": "NOT_EVALUABLE", "blocking_reasons": [], "error": str(exc),
                  "quality_score": None, "red_flags": []}
    return {
        "decision": result["decision"],
        "decision_label": DECISIONS.get(result["decision"], result["decision"]),
        "blocking_reasons": result["blocking_reasons"],
        "quality_score": result.get("quality_score"),
        "dimensions": result.get("dimensions"),
        "red_flags": [f["message"] for f in result.get("red_flags", [])],
        "inputs": {**{k: round(v, 3) for k, v in m.items()}, "days": days,
                   "risk_pct_per_trade": acc["risk_pct"], "num_parameters": len(TUNED_PARAMETERS),
                   "slippage_tested": slippage_tested},
        "budget": {**budget_share(trades, account), "capital": acc["capital"],
                   "max_risk_pct": acc["max_risk_pct"]},
    }


def from_backtest(path=BACKTEST):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    trades = data["trades"]
    if len(trades) != data["all"].get("trades"):
        print(f"::warning::backtest.json ne garde que {len(trades)} trades sur "
              f"{data['all'].get('trades')} : bilan calculé sur ceux-là.")
    # Le backtest prend un spread et un retard d'exécution (delay_min) : coûts testés.
    return data, review(trades, data["days"], slippage_tested=bool(data.get("spread")))


def from_live(path=SIGNALS):
    signals = json.loads(Path(path).read_text(encoding="utf-8")).get("signals", [])
    closed = sorted((s for s in signals if s.get("result_r") is not None),
                    key=lambda s: s["created_epoch"])
    trades = [{**s, "r": s["result_r"]} for s in closed]
    days = (closed[-1]["closed_epoch"] - closed[0]["created_epoch"]) / 86400 if closed else 0
    # Résultats réels du marché, mais sans glissement réel connu : coûts non validés.
    return review(trades, days, slippage_tested=False)


def format_review(res, title):
    i, b = res["inputs"], res["budget"]
    lines = [
        f"=== {title} ===",
        f"Verdict backtest-expert : {res['decision']} – {res['decision_label']}"
        + (f" (note {res['quality_score']}/100)" if res["quality_score"] is not None else ""),
    ]
    for reason in res["blocking_reasons"]:
        lines.append(f"  bloquant : {REASONS.get(reason, reason)}")
    lines.append(
        f"  {i['total_trades']} trades sur {i['days']:.0f} jours, {i['win_rate']:.0f} % gagnants, "
        f"gain moyen {i['avg_win_pct']:.2f} %, perte moyenne {i['avg_loss_pct']:.2f} %, "
        f"drawdown max {i['max_drawdown_pct']:.1f} % (à {i['risk_pct_per_trade']:g} % de risque par trade)")
    for flag in res["red_flags"]:
        lines.append(f"  alerte : {flag}")
    if b["checked"]:
        lines.append(
            f"  Compte de {b['capital']:g} $ : {b['tradable']}/{b['checked']} trades tenaient dans "
            f"{b['max_risk_pct']:g} % de risque au lot minimum.")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Bilan de qualité backtest-expert")
    ap.add_argument("--live", action="store_true", help="signaux réels clôturés au lieu du backtest")
    ap.add_argument("--max-dd", type=float, default=50.0, help="drawdown maximal accepté, en %%")
    ap.add_argument("--save", action="store_true", help="ajoute le bilan à docs/data/backtest.json")
    args = ap.parse_args()
    if args.live:
        print(format_review(from_live(), "Signaux réels clôturés"))
        return
    data, res = from_backtest()
    print(format_review(res, f"Backtest {data['days']} jours ({data.get('variant', '')})"))
    if args.save:
        data["quality"] = res
        BACKTEST.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Bilan ajouté à {BACKTEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
