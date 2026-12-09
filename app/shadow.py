"""Test discret (« shadow ») du moteur ICT / SMC pendant 8 semaines.

À chaque passage du bot, après le travail de l'ancien bot et sans jamais
l'influencer :
1. les setups ICT / SMC encore ouverts sont suivis sur les bougies M5 ;
2. tant que la période de test n'est pas finie, les nouveaux setups sont
   enregistrés dans data/smc_shadow.json.

Aucun message Telegram, aucune donnée publiée sur le dashboard (le fichier est
hors de docs/), aucun ordre. Une erreur ici est journalisée et ignorée.

Protocole fixé AVANT la collecte (ne pas le modifier pendant le test) :
- Règles : celles de config.SMC au démarrage, recopiées dans le fichier.
- Un setup est enregistré si son score atteint le seuil de base de sa session.
  Le seuil « +20 » (choisi sur l'in-sample le 09/12/2026) est évalué à part
  grâce au score enregistré.
- Un seul setup ouvert par marché et par moteur (les doublons sont comptés,
  pas enregistrés).
- Entrée théorique = prix au passage + spread + glissement estimés ; le
  résultat est suivi pour trois sorties (tp2 : stop à l'entrée au TP1 puis
  TP2, la sortie de référence ; partial ; tp1). Clôture au marché après
  `max_hours`. Si stop et objectif tombent dans la même bougie M5, le stop
  est retenu.
"""
import json
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import signals as sig
from . import smc_strategies as S
from .config import ACCOUNT, SLIPPAGE, SMC, SPREAD

SHADOW = Path("data/smc_shadow.json")
DURATION_DAYS = 56
EXITS = ("tp2", "partial", "tp1")
REFERENCE_EXIT = "tp2"


def iso(epoch):
    return datetime.fromtimestamp(int(epoch), timezone.utc).isoformat()


def load(path=SHADOW):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return None


def new_state(now):
    return {
        "started_at": iso(now), "started_epoch": now,
        "ends_at": iso(now + DURATION_DAYS * 86400), "ends_epoch": now + DURATION_DAYS * 86400,
        "protocol": {"rules": SMC, "account": ACCOUNT, "spread": SPREAD, "slippage": SLIPPAGE,
                     "reference_exit": REFERENCE_EXIT, "exits": list(EXITS),
                     "thresholds": {"base": SMC["min_score"],
                                    "plus20": {k: v + 20 for k, v in SMC["min_score"].items()}}},
        "duplicates_skipped": 0,
        "runs": 0,
        "setups": [],
    }


def _tracker(rec, mode):
    d = rec["direction"]
    risk = abs(rec["entry"] - rec["sl"])
    return {"direction": d, "created_epoch": rec["created_epoch"], "status": "actif",
            "sl": rec["sl"], "tp1": rec["tp1"], "tp2": rec["tp2"], "entry": rec["entry"], "risk": risk,
            "rr1": d * (rec["tp1"] - rec["entry"]) / risk, "rr2": d * (rec["tp2"] - rec["entry"]) / risk,
            "exit": mode, "max_hours": rec["max_hours"], "pip": None, "result_r": None,
            "closed_epoch": None, "closed_at": None}


def make_record(setup, m, now):
    key, d = setup["market"], setup["direction"]
    cost = SPREAD.get(key, 0.0) + SLIPPAGE.get(key, 0.0)
    entry = setup["entry"] + d * cost
    ctx = setup.pop("_ctx", None)
    rec = {
        "id": f"{key}-{setup['engine']}-{now}",
        "market": key, "session": setup["session"], "engine": setup["engine"], "type": setup["type"],
        "side": setup["side"], "direction": d,
        "created_epoch": now, "created_at": iso(now),
        "price_at_signal": setup["entry"], "entry": entry, "sl": setup["sl"],
        "tp1": setup["tp1"], "tp2": setup["tp2"],
        "rr1": round(d * (setup["tp1"] - entry) / abs(entry - setup["sl"]), 2),
        "rr2": round(d * (setup["tp2"] - entry) / abs(entry - setup["sl"]), 2),
        "tp1_target": setup["tp1_target"], "tp2_target": setup["tp2_target"],
        "zone": setup["zone"], "score": setup["score"], "score_detail": setup["score_detail"],
        "min_score": setup["min_score"],
        "confirmations": setup["confirmations"], "justification": setup["justification"],
        "invalidation": setup["invalidation"],
        "risk_at_min_lot_usd": setup["position"]["risk_at_min_lot_usd"],
        "risk_at_min_lot_pct": setup["position"]["risk_at_min_lot_pct"],
        "capital_needed_2pct": setup["position"]["capital_needed_2pct"],
        "tradable_20usd": setup["position"]["tradable"],
        "spread_estimate": SPREAD.get(key, 0.0), "slippage_estimate": SLIPPAGE.get(key, 0.0),
        "conditions": {
            "atr_m15": ctx["tf"]["M15"].atr_last if ctx else None,
            "atr_h1": ctx["tf"]["H1"].atr_last if ctx else None,
            "structure": S.context_summary(ctx)["structure"] if ctx else None,
            "old_bot_bias": m.get("bias"), "old_bot_score": m.get("score"),
            "news_near": (m.get("news_near") or {}).get("title"),
        },
        "max_hours": setup["max_hours"],
        "status": "actif", "result_r": None, "closed_at": None,
    }
    rec["outcomes"] = {mode: _tracker(rec, mode) for mode in EXITS}
    return rec


def update_open(state, key, m5, now):
    """Suit chaque mode de sortie jusqu'à sa propre clôture ; le statut affiché
    (et le blocage des doublons) est celui de la sortie de référence."""
    for rec in state["setups"]:
        if rec["market"] != key:
            continue
        open_modes = [t for t in rec["outcomes"].values() if t["status"] in sig.OPEN_STATES]
        if not open_modes:
            continue
        for t in open_modes:
            sig.track(t, m5, now)
        ref = rec["outcomes"][REFERENCE_EXIT]
        rec["status"] = ref["status"]
        rec["result_r"] = ref["result_r"]
        rec["closed_at"] = ref.get("closed_at")


def run(report, now, path=SHADOW):
    """Point d'entrée appelé par run_once. Ne lève jamais d'exception."""
    try:
        state = load(path) or new_state(now)
        collecting = now < state["ends_epoch"]
        state["runs"] += 1
        for key, m in report["markets"].items():
            frames = m.get("_frames")
            if "error" in m or frames is None:
                continue
            m5 = S.closed(frames["M5"], 300, now)
            update_open(state, key, m5, now)
            if not (collecting and m.get("market_open")):
                continue
            res = S.evaluate(key, frames, now)
            for s in res["setups"]:
                busy = any(r["market"] == key and r["engine"] == s["engine"] and r["status"] in sig.OPEN_STATES
                           for r in state["setups"])
                if busy:
                    state["duplicates_skipped"] += 1
                    continue
                s["_ctx"] = res["ctx"]
                rec = make_record(s, m, now)
                state["setups"].append(rec)
                print(f"[Shadow ICT/SMC] {rec['id']} {rec['side']} score {rec['score']} "
                      f"({'tradable' if rec['tradable_20usd'] else 'hors budget'})")
            print(f"[Shadow ICT/SMC] {key} : " + " · ".join(f"{k} : {v}" for k, v in res["status"].items()))
        if not collecting:
            state["finished"] = True
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    except Exception as exc:  # le test discret ne doit jamais gêner l'ancien bot
        print(f"::warning::Test ICT/SMC ignoré : {type(exc).__name__}: {exc}")
        traceback.print_exc()
