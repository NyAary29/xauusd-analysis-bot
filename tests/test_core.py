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


def test_value_per_001_lot():
    v = sig.value_per_001("XAUUSD", 3650, 3667, 3616, 3600)
    assert v == {"sl": 17.0, "tp1": 34.0, "tp2": 50.0}
    v = sig.value_per_001("EURUSD", 1.0820, 1.0830, 1.0800, 1.0790)
    assert v["sl"] == 1.0 and v["tp1"] == 2.0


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
            "rr1": 2.0, "rr2": 3.0, "risk": 1.0, "status": "actif", "pip": 0.1}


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
    assert events == ["tp1", "be"] and s["result_r"] == 1.0 and s["result_pips"] == 10.0


def test_exit_tp1_closes_everything():
    s = {**_signal(), "exit": "tp1"}
    assert sig.track(s, _m5([(100, 102.1, 99.9, 101.5)]), 600) == ["tp1_full"]
    assert s["result_r"] == 2.0


def test_exit_tp2_keeps_full_position():
    s = {**_signal(), "exit": "tp2"}
    events = sig.track(s, _m5([(100, 102.1, 99.9, 101.5), (101.5, 103.2, 101, 103)]), 900)
    assert events == ["tp1_be", "tp2"] and s["result_r"] == 3.0


def test_same_candle_sl_and_tp1_counts_as_loss():
    s = _signal(-1)
    assert sig.track(s, _m5([(100, 101.2, 97.9, 99)]), 600) == ["sl"]


def test_news_blocks_only_relevant_currency():
    events = [{"epoch": 10_000, "currency": "EUR", "title": "ECB Press Conference"}]
    assert news.blocking_event(events, "EURUSD", 10_000 - 300)
    assert news.blocking_event(events, "EURUSD", 10_000 - 1200) is None  # 20 min avant : averti, pas bloqué
    assert news.nearby_event(events, "EURUSD", 10_000 - 1200)
    assert news.blocking_event(events, "XAUUSD", 10_000) is None
    assert news.blocking_event(events, "EURUSD", 10_000 + 3600) is None
    assert news.blocking_event(None, "EURUSD", 10_000) is None


def test_stats_by_market():
    a = {**_signal(), "market": "EURUSD", "status": "sl", "result_r": -1.0}
    b = {**_signal(), "market": "XAUUSD", "status": "tp2", "result_r": 2.5}
    st = sig.stats([a, b])
    assert st["total_r"] == 1.5 and st["by_market"] == {"EURUSD": -1.0, "XAUUSD": 2.5}


def test_value_per_001_non_usd_quote():
    v = sig.value_per_001("USDJPY", 155.0, 155.5, 154.0, 153.5)
    assert v["sl"] == round(1000 * 0.5 / 155.0, 2)
    assert sig.value_per_001("GBPJPY", 200.0, 200.5, 199.0, 198.5) is None
    v = sig.value_per_001("GBPJPY", 200.0, 200.5, 199.0, 198.5, {"JPY": 155.0})
    assert v["tp1"] == round(1000 * 1.0 / 155.0, 2)


def test_news_currencies_per_market():
    assert news.CURRENCIES["XAUUSD"] == {"USD"}
    assert news.CURRENCIES["GBPJPY"] == {"GBP", "JPY"}


def _range_market(last, prev):
    return {
        "key": "EURUSD", "label": "EUR/USD", "decimals": 5, "pip": 0.0001, "market_open": True,
        "price": last["close"], "score": 0, "direction": 0, "strength": 0, "bias": "Neutre / range",
        "plan": {"kind": "range", "range": [1.0800, 1.0900], "sell_zone": [1.0880, 1.0900],
                 "buy_zone": [1.0800, 1.0820], "mid": 1.0850},
        "timeframes": {"M15": {"atr14": 0.0010, "recent": [prev, last]},
                       "M5": {"structure_event": None}, "H1": {"atr14": 0.0020}},
    }


def test_range_sell_on_rejection_at_top():
    prev = {"open": 1.0886, "high": 1.0895, "low": 1.0884, "close": 1.0893}
    last = {"open": 1.0893, "high": 1.0899, "low": 1.0884, "close": 1.0885}  # englobante baissière
    s, status = sig.detect(_range_market(last, prev), 10_000, [])
    assert s and s["side"] == "VENTE" and s["kind"] == "range", status
    assert s["sl"] > 1.0900 and s["tp1"] == 1.0850


def test_range_waits_in_the_middle():
    c = {"open": 1.0850, "high": 1.0855, "low": 1.0845, "close": 1.0852}
    s, status = sig.detect(_range_market(c, c), 10_000, [])
    assert s is None and "attente d'un bord" in status


def test_stop_too_wide_is_ignored():
    prev = {"open": 1.0886, "high": 1.0895, "low": 1.0884, "close": 1.0893}
    last = {"open": 1.0893, "high": 1.0899, "low": 1.0884, "close": 1.0885}
    params = {**sig.STRATEGY, "max_sl_atr": 0.5}
    s, status = sig.detect(_range_market(last, prev), 10_000, [], params)
    assert s is None and "Stop trop large" in status


def test_daily_loss_limit_blocks_market():
    prev = {"open": 1.0886, "high": 1.0895, "low": 1.0884, "close": 1.0893}
    last = {"open": 1.0893, "high": 1.0899, "low": 1.0884, "close": 1.0885}
    now = 86_400 * 10 + 50_000
    losses = [{"market": "EURUSD", "status": "sl", "closed_epoch": now - 3600 * i, "side": "VENTE"}
              for i in (1, 2)]
    params = {**sig.STRATEGY, "max_losses_per_day": 2, "cooldown_min": 0}
    s, status = sig.detect(_range_market(last, prev), now, losses, params)
    assert s is None and "stops touchés aujourd'hui" in status
    s, _ = sig.detect(_range_market(last, prev), now, losses[:1], params)
    assert s is not None
