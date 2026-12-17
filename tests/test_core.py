"""Tests rapides, sans réseau, des fonctions qui décident et suivent les signaux."""
import numpy as np
import pandas as pd

from app import analysis, news
from app import signals as sig
from app.indicators import swing_points
from app.telegram import format_signal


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


def _setup_market(setups, m5_recent=None, price=2010.0):
    return {
        "key": "XAUUSD", "label": "Or", "decimals": 2, "pip": 0.1, "market_open": True,
        "price": price, "score": 0, "direction": 0, "strength": 0, "bias": "Neutre",
        "plan": {"action": "Attendre", "text": ""}, "setups": setups,
        "timeframes": {"M15": {"atr14": 2.0, "recent": []}, "H1": {"atr14": 5.0},
                       "M5": {"structure_event": None, "atr14": 1.0, "recent": m5_recent or []}},
    }


def test_breakout_signal_and_staleness():
    plan = {"kind": "breakout", "direction": 1, "level": 2005.0, "candle_epoch": 3600 * 10,
            "zone": [2005.0, 2009.0], "trigger": "clôture H1 au-dessus de 2005.0",
            "stop": 2000.0, "tp1": 2030.0, "tp2": 2040.0}
    now = 3600 * 11 + 600
    s, status = sig.detect(_setup_market([plan]), now, [])
    assert s and s["kind"] == "cassure" and s["side"] == "ACHAT", status
    s, status = sig.detect(_setup_market([plan]), now + 3 * 3600, [])
    assert s is None and "trop ancienne" in status


def test_scalp_needs_m5_rejection_and_has_short_life():
    plan = {"kind": "scalp", "direction": 1, "zone": [2008.0, 2009.0],
            "stop": 2006.0, "tp1": 2015.0, "tp2": 2020.0}
    prev = {"open": 2009.5, "high": 2009.6, "low": 2008.8, "close": 2008.9}
    last = {"open": 2009.0, "high": 2010.2, "low": 2007.9, "close": 2010.0}  # rejet haussier
    s, status = sig.detect(_setup_market([plan], [prev, last]), 10_000, [])
    assert s and s["kind"] == "scalp" and s["max_hours"] == sig.STRATEGY["scalp_max_hours"], status
    flat = {"open": 2009.1, "high": 2009.2, "low": 2008.9, "close": 2009.0}  # bougie rouge
    s, status = sig.detect(_setup_market([plan], [flat, flat]), 10_000, [])
    assert s is None and "rejet M5" in status


def test_open_swing_signal_does_not_block_scalp_same_side():
    plan = {"kind": "scalp", "direction": 1, "zone": [2008.0, 2009.0],
            "stop": 2006.0, "tp1": 2015.0, "tp2": 2020.0}
    prev = {"open": 2009.5, "high": 2009.6, "low": 2008.8, "close": 2008.9}
    last = {"open": 2009.0, "high": 2010.2, "low": 2007.9, "close": 2010.0}
    open_buy = {"market": "XAUUSD", "status": "actif", "kind": "tendance", "side": "ACHAT", "direction": 1}
    s, _ = sig.detect(_setup_market([plan], [prev, last]), 10_000, [open_buy])
    assert s is not None
    open_sell = {**open_buy, "side": "VENTE", "direction": -1}
    s, status = sig.detect(_setup_market([plan], [prev, last]), 10_000, [open_sell])
    assert s is None and "déjà en cours" in status


def _rsi_tfs(prev, now_, h4=0):
    candle = {"epoch": 3600 * 10, "open": 2004.0, "high": 2011.0, "low": 2002.0, "close": 2010.0}
    return {"H1": {"rsi14": now_, "rsi14_prev": prev, "atr14": 5.0, "recent": [candle]}, "H4": {"score": h4}}


def _rsi_plan(monkeypatch, prev, now_, h4=0, **params):
    for k, v in {"rsi_tf": "H1", "rsi_low": 30, "rsi_min_h4": None, **params}.items():
        monkeypatch.setitem(analysis.STRATEGY, k, v)
    return analysis.build_rsi_plan(_rsi_tfs(prev, now_, h4), {"resistances": [], "supports": []}, 2010.0, 2)


def test_rsi_plan_only_when_leaving_an_extreme(monkeypatch):
    buy = _rsi_plan(monkeypatch, 28, 33)
    assert buy["direction"] == 1 and buy["stop"] == 2001.0 and buy["tp1"] == 2028.0
    assert _rsi_plan(monkeypatch, 72, 68)["direction"] == -1
    assert _rsi_plan(monkeypatch, 28, 29) is None      # toujours en survente
    assert _rsi_plan(monkeypatch, 35, 45) is None      # pas de zone extrême
    assert _rsi_plan(monkeypatch, None, 45) is None


def test_rsi_plan_h4_filter(monkeypatch):
    assert _rsi_plan(monkeypatch, 28, 33, h4=-40, rsi_min_h4=15) is None
    assert _rsi_plan(monkeypatch, 28, 33, h4=40, rsi_min_h4=15)["direction"] == 1


def test_rsi_signal_freshness_and_one_position(monkeypatch):
    plan = _rsi_plan(monkeypatch, 28, 33)
    now = 3600 * 11 + 60
    s, status = sig.detect(_setup_market([plan]), now, [])
    assert s and s["kind"] == "rsi" and s["side"] == "ACHAT", status
    assert "RSI" in format_signal(s)
    s, status = sig.detect(_setup_market([plan]), now + 3600, [])
    assert s is None and "trop ancienne" in status
    open_buy = {"market": "XAUUSD", "status": "actif", "kind": "tendance", "side": "ACHAT", "direction": 1}
    s, status = sig.detect(_setup_market([plan]), now, [open_buy])
    assert s is None and "déjà en cours" in status
