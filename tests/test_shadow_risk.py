"""Tests : risque réel dans les signaux de l'ancien bot, correctif du suivi après
TP1, test discret ICT / SMC et son rapport."""
import json
import re

import pandas as pd

from app import shadow, shadow_report
from app import signals as sig
from app import smc_strategies as S
from app.risk import OUT_OF_BUDGET
from app.telegram import format_signal
from tests.test_smc import synthetic_frames


def candles(rows):
    return pd.DataFrame([{"epoch": e, "open": o, "high": h, "low": l, "close": c} for e, o, h, l, c in rows])


def base_signal(**kw):
    s = {"direction": 1, "created_epoch": 0, "status": "actif", "sl": 90.0, "tp1": 110.0, "tp2": 130.0,
         "rr1": 1.0, "rr2": 3.0, "entry": 100.0, "risk": 10.0, "exit": "partial", "max_hours": 72,
         "pip": None, "result_r": None}
    s.update(kw)
    return s


# --------------------------------------------------------------------------
# Suivi des signaux : correctif après TP1
# --------------------------------------------------------------------------

def test_track_after_tp1_ignores_candles_before_tp1():
    s = base_signal()
    first = candles([(300, 100, 101, 99.5, 100.5), (600, 100.5, 111, 100.4, 110)])
    assert sig.track(s, first, 700) == ["tp1"]
    later = pd.concat([first, candles([(900, 110, 112, 108, 111)])])
    # La bougie de 300 (bas 99.5, sous l'entrée) précède le TP1 : elle ne clôture pas le trade.
    assert sig.track(s, later, 1000) == []
    assert s["status"] == "tp1"
    back = pd.concat([later, candles([(1200, 111, 111, 99.9, 100)])])
    assert sig.track(s, back, 1300) == ["be"]


# --------------------------------------------------------------------------
# Risque réel dans les signaux de l'ancien bot
# --------------------------------------------------------------------------

def telegram_signal(market, entry, sl, tp1, tp2, exit_mode, pip, decimals):
    d = 1 if tp1 > entry else -1
    s = {"market": market, "label": market, "emoji": "", "kind": "tendance", "side": "ACHAT" if d > 0 else "VENTE",
         "direction": d, "decimals": decimals, "pip": pip, "order_type": "market", "entry": entry,
         "max_entry": entry, "sl": sl, "tp1": tp1, "tp2": tp2, "rr1": 2.0, "rr2": 3.0, "zone": [entry, entry],
         "bias": "Haussier modéré", "max_hours": 72, "score": 40, "confirmation": "test",
         "created_at": "2026-12-09T10:00:00+00:00", "valid_until": "2026-12-09T10:30:00+00:00",
         "exit": exit_mode, "per_001": None, "news_warning": None}
    s["risk_check"] = sig._risk_check(market, entry, sl, tp1, tp2, exit_mode, None)
    return s


def test_gold_signal_shows_out_of_budget():
    s = telegram_signal("XAUUSD", 3768.61, 3623.75, 3991.78, 4100.0, "partial", 0.1, 2)
    text = re.sub("<[^>]+>", "", format_signal(s))
    assert OUT_OF_BUDGET in text
    assert "290.62 $" in text                 # 2 × 0.01 lot × 100 × (144.86 + 0.35 + 0.10)
    assert "Capital nécessaire : 14 531 $ (risque 2 %)" in text
    assert "Capital minimal conseillé" not in text  # ancien avertissement remplacé par le bloc RISQUE


def test_eurusd_signal_within_budget_shows_lot_and_risk():
    s = telegram_signal("EURUSD", 1.08300, 1.08320, 1.08260, 1.08240, "tp2", 0.0001, 5)
    text = re.sub("<[^>]+>", "", format_signal(s))
    assert OUT_OF_BUDGET not in text
    assert "Lot à utiliser : 0.01" in text
    assert "0.34 $ soit 1.7 %" in text


def test_signal_without_risk_check_keeps_old_warning():
    s = telegram_signal("EURUSD", 1.083, 1.0832, 1.0826, 1.0824, "partial", 0.0001, 5)
    s["risk_check"] = None
    s["per_001"] = {"sl": 2.0, "tp1": 4.0, "tp2": 6.0}
    assert "Capital minimal conseillé" in format_signal(s)


# --------------------------------------------------------------------------
# Test discret ICT / SMC
# --------------------------------------------------------------------------

def fake_report(frames, open_=True):
    return {"markets": {"XAUUSD": {"key": "XAUUSD", "market_open": open_, "bias": "Neutre", "score": 0,
                                   "_frames": frames}}}


def test_shadow_records_and_tracks_without_raising(tmp_path, monkeypatch):
    frames = synthetic_frames()
    end = int(frames["M5"]["epoch"].iloc[-1])
    path = tmp_path / "shadow.json"
    # Seuils à 0 pour obtenir des setups sur des données synthétiques.
    monkeypatch.setitem(S.SMC, "min_score", {k: 0 for k in S.SMC["min_score"]})
    t0 = end - 10 * 86400
    for t in range(t0, end, 900):
        cut = {k: v[v["epoch"] <= t] for k, v in frames.items()}
        shadow.run(fake_report(cut), t + 60, path)
    state = json.loads(path.read_text())
    assert state["runs"] > 0 and state["setups"]
    rec = state["setups"][0]
    for field in ("market", "session", "engine", "entry", "sl", "tp1", "tp2", "score", "justification",
                  "risk_at_min_lot_usd", "spread_estimate", "conditions", "outcomes"):
        assert field in rec
    assert set(rec["outcomes"]) == set(shadow.EXITS)
    # Une seule position ouverte par marché et par moteur.
    for e in S.ENGINES:
        assert sum(1 for r in state["setups"] if r["engine"] == e and r["status"] in sig.OPEN_STATES) <= 1
    closed = [r for r in state["setups"] if r["result_r"] is not None]
    assert closed
    # Entrée théorique = prix au signal + spread + glissement.
    d = rec["direction"]
    assert abs(rec["entry"] - rec["price_at_signal"] - d * (rec["spread_estimate"] + rec["slippage_estimate"])) < 1e-9


def test_shadow_stops_collecting_after_eight_weeks(tmp_path):
    path = tmp_path / "shadow.json"
    state = shadow.new_state(1_000_000)
    path.write_text(json.dumps(state))
    frames = synthetic_frames()
    now = 1_000_000 + 57 * 86400
    shadow.run(fake_report(frames), now, path)
    out = json.loads(path.read_text())
    assert out["finished"] and out["setups"] == []


def test_shadow_never_raises(tmp_path, capsys):
    shadow.run({"markets": {"XAUUSD": {"market_open": True, "_frames": {"M5": "cassé"}}}}, 10**9,
               tmp_path / "s.json")
    assert "Test ICT/SMC ignoré" in capsys.readouterr().out


def test_shadow_report_compares_both(tmp_path, monkeypatch):
    frames = synthetic_frames()
    end = int(frames["M5"]["epoch"].iloc[-1])
    path = tmp_path / "shadow.json"
    monkeypatch.setitem(S.SMC, "min_score", {k: 0 for k in S.SMC["min_score"]})
    for t in range(end - 6 * 86400, end, 900):
        shadow.run(fake_report({k: v[v["epoch"] <= t] for k, v in frames.items()}), t + 60, path)
    state = json.loads(path.read_text())
    old = [{"created_epoch": state["started_epoch"] + 3600, "result_r": 1.5, "status": "tp2",
            "market": "XAUUSD"}]
    text = shadow_report.build(state, old, now=end)
    assert "Comparaison globale" in text and "Ancien bot" in text and "ICT / SMC par stratégie" in text
    assert "aucune conclusion statistique possible" in text
