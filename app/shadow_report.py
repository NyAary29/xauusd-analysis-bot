"""Rapport du test discret : ancien bot contre moteur ICT / SMC, sur la même période.

    python -m app.shadow_report                    # rapport Markdown à l'écran
    python -m app.shadow_report --out rapport.md   # et dans un fichier

Les deux sont mesurés en R (multiple du risque) sur les trades clôturés
pendant la période du test (data/smc_shadow.json). L'ancien bot : signaux réels
de docs/data/signals.json (sortie partielle jusqu'au 15/12/2026, puis tout au
TP2 avec stop à l'entrée au TP1). ICT / SMC : sortie de référence
« tp2 », au seuil de base, puis au seuil +20, puis avec les autres sorties.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from . import smc
from .backtest import summarize
from .config import ACCOUNT
from .shadow import EXITS, REFERENCE_EXIT, SHADOW

SIGNALS = Path("docs/data/signals.json")
MARKETS = ("XAUUSD", "EURUSD")
ENGINES = ("trend", "reversal", "breakout")
SESSIONS = ("overlap", "london", "newyork", "asia", "off")
MIN_TRADES = 30          # en dessous, le rapport le dit : pas de conclusion possible


def budget_usd():
    """Risque maximal au lot minimum pour le compte actuel (ACCOUNT)."""
    return ACCOUNT["capital"] * ACCOUNT["max_risk_pct"] / 100


def fits(risk_usd):
    """Le trade tient-il dans le budget du compte actuel ? Recalculé à partir du risque
    enregistré, pour que tout le test soit jugé avec le même capital."""
    return risk_usd is not None and risk_usd <= budget_usd() + 1e-9


def old_bot_trades(signals, start, end):
    out = []
    for s in signals:
        if not (start <= s["created_epoch"] < end) or s.get("result_r") is None:
            continue
        out.append({"r": s["result_r"], "status": s["status"], "market": s["market"],
                    "engine": "ancien", "session": smc.session_name(s["created_epoch"]),
                    "tradable": fits((s.get("risk_check") or {}).get("risk_at_min_lot_usd"))})
    return out


def smc_trades(state, exit_mode=REFERENCE_EXIT, threshold="base"):
    need = state["protocol"]["thresholds"][threshold]
    out = []
    for rec in state["setups"]:
        t = rec["outcomes"][exit_mode]
        if t["result_r"] is None or rec["score"] < need[rec["session"]]:
            continue
        out.append({"r": t["result_r"], "status": t["status"], "market": rec["market"],
                    "engine": rec["engine"], "session": rec["session"],
                    "tradable": fits(rec["risk_at_min_lot_usd"]),
                    "usd_min_lot": t["result_r"] * rec["risk_at_min_lot_usd"]})
    return out


def row(name, trades):
    s = summarize(trades)
    if not s["trades"]:
        return f"| {name} | 0 | — | — | — | — | — |"
    pf = "∞" if s["profit_factor"] is None else f"{s['profit_factor']:.2f}"
    return (f"| {name} | {s['trades']} | {s['win_rate']} % | {pf} | {s['expectancy_r']:+.2f} R | "
            f"{s['total_r']:+.1f} R | {s['max_drawdown_r']:.1f} R |")


HEADER = ["| | Trades | Réussite | Profit Factor | Expectancy | Total | Drawdown max |",
          "|---|---|---|---|---|---|---|"]


def table(title, groups):
    lines = [f"### {title}", "", *HEADER]
    lines += [row(name, tr) for name, tr in groups]
    return lines + [""]


def build(state, signals, now=None):
    now = now or int(datetime.now(timezone.utc).timestamp())
    start, end = state["started_epoch"], min(state["ends_epoch"], now)
    old = old_bot_trades(signals, start, end)
    new = smc_trades(state)
    new20 = smc_trades(state, threshold="plus20")
    done = now >= state["ends_epoch"]
    fmt = lambda e: datetime.fromtimestamp(e, timezone.utc).strftime("%d/%m/%Y")
    lines = [f"# Test discret ICT / SMC : rapport du {fmt(now)}", "",
             f"Période : {fmt(start)} → {fmt(state['ends_epoch'])}"
             + ("" if done else f" (**en cours**, {(now - start) // 86400} jours sur 56)"), "",
             f"Setups ICT / SMC enregistrés : {len(state['setups'])} "
             f"(dont {sum(1 for r in state['setups'] if r['status'] in ('actif', 'tp1'))} encore ouverts) · "
             f"doublons ignorés : {state.get('duplicates_skipped', 0)} · passages : {state.get('runs', 0)}", ""]
    if min(len(old), len(new)) < MIN_TRADES:
        lines += [f"⚠️ **Moins de {MIN_TRADES} trades clôturés d'un côté au moins : aucune conclusion "
                  "statistique possible.** Les chiffres ci-dessous sont descriptifs.", ""]
    lines += table("Comparaison globale", [
        ("Ancien bot (signaux réels, sortie de chaque signal)", old),
        (f"ICT / SMC, seuil de base, sortie {REFERENCE_EXIT}", new),
        (f"ICT / SMC, seuil +20, sortie {REFERENCE_EXIT}", new20)])
    lines += table("Par instrument", [(f"{who} · {m}", [t for t in tr if t["market"] == m])
                                      for who, tr in (("Ancien bot", old), ("ICT / SMC", new)) for m in MARKETS])
    lines += table("ICT / SMC par stratégie", [(e, [t for t in new if t["engine"] == e]) for e in ENGINES])
    lines += table("Par session", [(f"{who} · {smc.SESSION_LABELS[k]}", [t for t in tr if t["session"] == k])
                                   for who, tr in (("Ancien bot", old), ("ICT / SMC", new)) for k in SESSIONS])
    lines += table("ICT / SMC selon la sortie (seuil de base)",
                   [(mode, smc_trades(state, mode)) for mode in EXITS])
    ok = [t for t in new if t["tradable"]]
    lines += [f"### Compte de {ACCOUNT['capital']:g} $", "",
              f"- ICT / SMC : {len(ok)} trades sur {len(new)} sous {budget_usd():.2f} $ de risque au lot minimum "
              f"({ACCOUNT['max_risk_pct']:g} %), résultat {sum(t['usd_min_lot'] for t in ok):+.2f} $ au lot minimum.",
              f"- Ancien bot : {sum(1 for t in old if t['tradable'])} signaux sur {len(old)} dans le budget.",
              "", "_Règles ICT / SMC figées pendant le test (voir `protocol` dans data/smc_shadow.json). "
              "Toute modification devra être validée sur de nouvelles données._"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Rapport du test discret ICT / SMC")
    ap.add_argument("--out")
    args = ap.parse_args()
    if not SHADOW.exists():
        raise SystemExit(f"{SHADOW} introuvable : le test n'a pas encore tourné.")
    state = json.loads(SHADOW.read_text(encoding="utf-8"))
    signals = json.loads(SIGNALS.read_text(encoding="utf-8")).get("signals", []) if SIGNALS.exists() else []
    text = build(state, signals)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
