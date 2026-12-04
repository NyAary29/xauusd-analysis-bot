"""Tests rapides, sans réseau, des fonctions qui décident et suivent les signaux."""
import numpy as np
import pandas as pd

from app import news
from app import signals as sig
from app.indicators import swing_points


def test_swing_points_finds_obvious_pivots():
    high = [1, 2, 3, 9, 3, 2, 1, 2, 3, 4]
    low = [5, 4, 3, 2, 3, 4, 0.5, 4, 5, 6]
    highs, lows = swing_points(pd.DataFrame({"high": high, "low": low}), 3, 3)
    assert highs == [(3, 9.0)]
    assert lows == [(6, 0.5)]


def test_gold_is_high_risk_on_small_account():
    money = {"capital": 20, "risk_pct": 5, "min_lot": 0.01, "lot_step": 0.01, "max_lot": 100}
    mo = sig.size_position("XAUUSD", 3650, 3667, 3616, 3600, money)
    assert mo["mode"] == "eleve" and mo["lot"] == 0.01
    assert mo["loss_sl"] == 17.0 and mo["capital_needed"] == 340


def test_eurusd_within_limit_on_small_account():
    money = {"capital": 20, "risk_pct": 5, "min_lot": 0.01, "lot_step": 0.01, "max_lot": 100}
    mo = sig.size_position("EURUSD", 1.0820, 1.0830, 1.0800, 1.0790, money)
    assert mo["mode"] == "normal" and mo["loss_sl"] <= mo["max_loss"]


def _m15(last, prev):
    return {"timeframes": {"M15": {"recent": [prev, last]}, "M5": {"structure_event": None}}}


def test_rejection_candle_confirms_buy():
    prev = {"open": 10, "high": 10.2, "low": 9.6, "close": 9.7}
    last = {"open": 9.8, "high": 10.0, "low": 9.0, "close": 9.95}  # longue mèche basse
    assert sig.confirmation(_m15(last, prev), True, 9.2, 9.5, "strict_m15")


def test_plain_green_candle_is_not_enough():
    prev = {"open": 9.7, "high": 9.9, "low": 9.6, "close": 9.8}
    last = {"open": 9.80, "high": 10.3, "low": 9.79, "close": 9.85}  # petite bougie, grande mèche haute
    assert not sig.confirmation(_m15(last, prev), True, 9.2, 9.5, "strict_m15")


def _signal(direction=1):
    return {"direction": direction, "created_epoch": 0, "entry": 100.0, "sl": 99.0 if direction > 0 else 101.0,
            "tp1": 102.0 if direction > 0 else 98.0, "tp2": 103.0 if direction > 0 else 97.0,
            "rr1": 2.0, "rr2": 3.0, "risk": 1.0, "status": "actif", "money": {}}


def _m5(rows):
    return pd.DataFrame([{"epoch": 300 * (i + 1), "open": o, "high": h, "low": lo, "close": c}
                         for i, (o, h, lo, c) in enumerate(rows)])


def test_track_stop_loss():
    s = _signal()
    assert sig.track(s, _m5([(100, 100.5, 98.9, 99.2)]), 600) == ["sl"]
    assert s["result_r"] == -1.0


def test_track_tp1_then_breakeven():
    s = _signal()
    events = sig.track(s, _m5([(100, 102.1, 99.9, 101.5), (101.5, 101.6, 99.9, 100.1)]), 900)
    assert events == ["tp1", "be"] and s["result_r"] == 1.0


def test_same_candle_sl_and_tp1_counts_as_loss():
    s = _signal(-1)
    assert sig.track(s, _m5([(100, 101.2, 97.9, 99)]), 600) == ["sl"]


def test_news_blocks_only_relevant_currency():
    events = [{"epoch": 10_000, "currency": "EUR", "title": "ECB Press Conference"}]
    assert news.blocking_event(events, "EURUSD", 10_000 - 600)
    assert news.blocking_event(events, "XAUUSD", 10_000) is None
    assert news.blocking_event(events, "EURUSD", 10_000 + 3600) is None
    assert news.blocking_event(None, "EURUSD", 10_000) is None


def test_stats_split_by_risk():
    a = {**_signal(), "status": "sl", "result_r": -1.0, "result_usd": -1.0, "money": {"mode": "normal"}}
    b = {**_signal(), "status": "tp2", "result_r": 2.5, "result_usd": 40.0, "money": {"mode": "eleve"}}
    st = sig.stats([a, b])
    assert st["normal"]["total_r"] == -1.0 and st["eleve"]["total_r"] == 2.5 and st["closed"] == 2
