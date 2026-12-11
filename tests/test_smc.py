"""Tests du moteur ICT / SMC, des stratégies et du calcul de risque (sans réseau)."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from app import risk as rk
from app import smc
from app import smc_strategies as S


def frame(rows, start=1_700_000_000, step=900):
    """rows : liste de (open, high, low, close)."""
    return pd.DataFrame([{"open": o, "high": h, "low": l, "close": c, "epoch": start + i * step}
                         for i, (o, h, l, c) in enumerate(rows)])


def zigzag(points, per_leg=4):
    """Bougies qui relient les points successifs par des jambes droites."""
    rows = []
    for a, b in zip(points, points[1:]):
        for k in range(per_leg):
            o = a + (b - a) * k / per_leg
            c = a + (b - a) * (k + 1) / per_leg
            rows.append((o, max(o, c) + 0.05, min(o, c) - 0.05, c))
    return frame(rows)


def ep(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())


# --------------------------------------------------------------------------
# Price action
# --------------------------------------------------------------------------

def test_candle_patterns():
    df = frame([(10, 10.2, 9.4, 9.5), (9.4, 10.4, 9.3, 10.3)])
    o, h, l, c, _ = smc.arrays(df)
    assert smc.engulfing(o, h, l, c, 1, 1)
    assert not smc.engulfing(o, h, l, c, 1, -1)
    pin = frame([(10, 10.1, 9.0, 10.05)])
    assert smc.pin_bar(*smc.arrays(pin)[:4], 0, 1)
    assert not smc.pin_bar(*smc.arrays(pin)[:4], 0, -1)
    rej = frame([(9.7, 10.0, 9.0, 9.95)])
    assert smc.rejection(*smc.arrays(rej)[:4], 0, 1)


def test_displacement_needs_big_body():
    rows = [(10, 10.6, 9.4, 10.1)] * 20 + [(10, 12.1, 9.95, 12)]
    df = frame(rows)
    o, h, l, c, _ = smc.arrays(df)
    atr = smc.atr_array(df)
    assert smc.displacement(o, h, l, c, atr, 20, 1)
    assert not smc.displacement(o, h, l, c, atr, 19, 1)


# --------------------------------------------------------------------------
# Structure
# --------------------------------------------------------------------------

def test_structure_bos_then_choch():
    # Hausse en escalier (HH/HL), puis chute sous le dernier creux.
    df = zigzag([100, 105, 102, 108, 104, 111, 107, 114, 101, 99])
    st = smc.structure(df, 2, 2)
    types = [(e["type"], e["dir"]) for e in st["events"]]
    assert ("BOS", 1) in types
    assert types[-1] == ("CHoCH", -1)
    assert st["trend"] == -1
    labels = {s["label"] for s in st["swings"] if s["label"]}
    assert {"HH", "HL"} <= labels


def test_structure_has_no_lookahead():
    df = zigzag([100, 105, 102, 108, 104, 111, 107, 114, 101, 99, 103, 97])
    full = smc.structure(df, 2, 2)["events"]
    for k in range(10, len(df)):
        part = smc.structure(df.iloc[:k], 2, 2)["events"]
        expected = [(e["idx"], e["dir"], e["type"]) for e in full if e["idx"] < k]
        assert [(e["idx"], e["dir"], e["type"]) for e in part] == expected


# --------------------------------------------------------------------------
# FVG, Order Blocks, Breakers
# --------------------------------------------------------------------------

def test_fvg_and_inverse():
    rows = [(10, 10.2, 9.8, 10)] * 15 + [(10, 10.2, 9.9, 10.1), (10.1, 11.5, 10.1, 11.4),
                                         (11.4, 11.8, 10.6, 11.7), (11.7, 11.8, 11.0, 11.1),
                                         (11.1, 11.2, 9.9, 10.0)]
    df = frame(rows)
    fv = smc.fair_value_gaps(df)
    bull = [f for f in fv if f["dir"] == 1]
    assert bull and bull[0]["bottom"] == pytest.approx(10.2) and bull[0]["top"] == pytest.approx(10.6)
    assert bull[0]["touched"] == 19 and bull[0]["invalid"] == 19
    inv = smc.inverse_fvgs(fv)
    assert inv and inv[0]["dir"] == -1 and inv[0]["created"] == 19


def test_order_block_and_breaker():
    df = zigzag([100, 105, 102, 108, 104, 111, 107, 114, 95])
    st = smc.structure(df, 2, 2)
    obs = smc.order_blocks(df, st["events"])
    bull = [o for o in obs if o["dir"] == 1]
    assert bull
    ob = bull[-1]
    o, _, _, c, _ = smc.arrays(df)
    assert c[ob["ob_idx"]] < o[ob["ob_idx"]]           # dernière bougie rouge avant la hausse
    assert ob["invalid"] is not None                   # la chute finale traverse l'OB
    br = smc.breakers(obs)
    assert any(b["dir"] == -1 for b in br)


def test_detections_have_no_lookahead():
    rng = np.random.default_rng(3)
    x = 100 + np.cumsum(rng.normal(0, 0.5, 300))
    rows = [(a, max(a, b) + abs(rng.normal(0, .2)), min(a, b) - abs(rng.normal(0, .2)), b)
            for a, b in zip(x[:-1], x[1:])]
    df = frame(rows)
    st_full = smc.structure(df, 2, 2)
    full_obs = {(o["created"], o["dir"], o["top"], o["bottom"]) for o in smc.order_blocks(df, st_full["events"])}
    full_fvg = {(f["created"], f["dir"], f["top"], f["bottom"]) for f in smc.fair_value_gaps(df)}
    for k in (100, 180, 250):
        part = df.iloc[:k]
        st = smc.structure(part, 2, 2)
        obs = {(o["created"], o["dir"], o["top"], o["bottom"]) for o in smc.order_blocks(part, st["events"])}
        fvg = {(f["created"], f["dir"], f["top"], f["bottom"]) for f in smc.fair_value_gaps(part)}
        assert obs == {x for x in full_obs if x[0] < k}
        assert fvg == {x for x in full_fvg if x[0] < k}


# --------------------------------------------------------------------------
# Liquidité
# --------------------------------------------------------------------------

def test_sweep_versus_break():
    rows = [(10, 10.2, 9.8, 10)] * 5 + [(10, 10.1, 9.5, 9.9)]
    assert smc.find_sweep(frame(rows), 9.7, 0, 1) == 5           # mèche sous 9.7, clôture au-dessus
    rows[-1] = (10, 10.1, 9.5, 9.6)
    assert smc.find_sweep(frame(rows), 9.7, 0, 1) is None        # clôture sous le niveau : cassure


def test_equal_highs_and_unswept_pools():
    df = zigzag([100, 110, 104, 110.02, 103, 106])
    st = smc.structure(df, 2, 2)
    pools = smc.liquidity_pools(df, st["swings"], atr_value=2.0)
    labels = [p["label"] for p in pools["BSL"]]
    assert "equal highs" in labels


def test_premium_discount():
    rng = {"high": 110, "low": 100, "eq": 105}
    assert smc.zone_position(102, rng) == pytest.approx(0.2)
    assert smc.zone_position(108, rng) > 0.5


# --------------------------------------------------------------------------
# Sessions et changements d'heure
# --------------------------------------------------------------------------

def test_sessions_follow_daylight_saving():
    assert smc.session_flags(ep("2026-07-01T07:30:00"))["london"]        # 08:30 à Londres (BST)
    assert not smc.session_flags(ep("2026-12-01T07:30:00"))["london"]    # 07:30 à Londres (GMT)
    assert smc.session_flags(ep("2026-07-01T12:30:00"))["newyork"]       # 08:30 à New York (EDT)
    assert not smc.session_flags(ep("2026-12-01T12:30:00"))["newyork"]   # 07:30 à New York (EST)
    assert smc.session_name(ep("2026-12-01T14:00:00")) == "overlap"
    assert smc.session_name(ep("2026-12-01T03:00:00")) == "asia"


# --------------------------------------------------------------------------
# Risque
# --------------------------------------------------------------------------

def test_gold_is_out_of_budget_for_20_usd():
    pos = rk.position("XAUUSD", 3750.0, 3740.0, 3770.0, 3780.0)
    # 0.01 lot x 100 onces x (10 + 0.35 spread + 0.10 glissement) = 10.45 $
    assert pos["risk_at_min_lot_usd"] == pytest.approx(10.45)
    assert not pos["tradable"] and pos["lot"] == 0.0
    assert pos["label"] == rk.OUT_OF_BUDGET
    assert pos["capital_needed_2pct"] == pytest.approx(522, abs=1)
    assert pos["capital_needed_1pct"] == pytest.approx(1045, abs=1)


def test_eurusd_tight_stop_fits_two_percent():
    pos = rk.position("EURUSD", 1.08000, 1.07980)     # 2 pips + 1.2 spread + 0.2 glissement = 3.4 pips
    assert pos["risk_at_min_lot_usd"] == pytest.approx(0.34)
    assert pos["tradable"] and pos["lot"] == 0.01
    assert pos["risk_pct"] == pytest.approx(1.7)
    wide = rk.position("EURUSD", 1.08000, 1.07970)     # 4.4 pips -> 0.44 $ > 0.40 $
    assert not wide["tradable"]


def test_partial_exit_needs_two_minimum_lots():
    one = rk.position("EURUSD", 1.08, 1.0798, exit_mode="tp2")
    two = rk.position("EURUSD", 1.08, 1.0798, exit_mode="partial")
    assert two["risk_at_min_lot_usd"] == pytest.approx(2 * one["risk_at_min_lot_usd"])


def test_lot_scales_down_never_up_with_bigger_account():
    pos = rk.position("EURUSD", 1.08, 1.0790, account={"capital": 1000})   # 10 + 1.4 pips
    assert pos["lot"] == 0.08                       # 10 $ / (11.4 pips x 10 $ par lot et pip) = 0.087
    assert pos["risk_usd"] <= 10


def test_daily_guard():
    g = rk.DailyGuard(account={"capital": 20.0})
    assert g.allows([], 0)[0]
    assert not g.allows([], 1)[0]
    assert not g.allows([-0.2, -0.2], 0)[0]
    assert not g.allows([-0.6], 0)[0]               # 3 % de 20 $


# --------------------------------------------------------------------------
# Stratégies sur données synthétiques
# --------------------------------------------------------------------------

def synthetic_frames(days=50, seed=7):
    rng = np.random.default_rng(seed)
    n = days * 288
    start = ep("2026-10-05T00:00:00")
    drift = np.sin(np.arange(n) / 900) * 0.15
    x = 3700 + np.cumsum(rng.normal(drift, 1.5, n))
    o = np.concatenate([[3700], x[:-1]])
    hi = np.maximum(o, x) + np.abs(rng.normal(0, 0.8, n))
    lo = np.minimum(o, x) - np.abs(rng.normal(0, 0.8, n))
    m5 = pd.DataFrame({"open": o, "high": hi, "low": lo, "close": x, "epoch": start + 300 * np.arange(n)})
    frames = {"M5": m5}
    for tf, sec in (("M15", 900), ("H1", 3600), ("H4", 14400), ("D1", 86400)):
        g = (m5["epoch"] // sec) * sec
        frames[tf] = m5.groupby(g).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                                       close=("close", "last")).reset_index(names="epoch")
    return frames


def test_closed_drops_forming_candle():
    df = frame([(1, 1, 1, 1)] * 3, start=0, step=900)
    assert len(S.closed(df, 900, 1800)) == 2
    assert len(S.closed(df, 900, 2700)) == 3


def test_engines_produce_consistent_setups_without_lookahead():
    frames = synthetic_frames()
    end = int(frames["M5"]["epoch"].iloc[-1])
    p = {"min_score": {k: 0 for k in S.SMC["min_score"]}}
    found = 0
    for t in range(end - 12 * 86400, end, 900 * 5):
        r = S.evaluate("XAUUSD", frames, t + 60, p)
        cut = {k: v[v["epoch"] <= t + 60] for k, v in frames.items()}
        r2 = S.evaluate("XAUUSD", cut, t + 60, p)
        assert [(s["engine"], s["entry"], s["sl"]) for s in r["setups"]] == \
               [(s["engine"], s["entry"], s["sl"]) for s in r2["setups"]]
        for s in r["setups"]:
            found += 1
            d = s["direction"]
            assert d * (s["entry"] - s["sl"]) > 0
            assert d * (s["tp1"] - s["entry"]) > 0 and d * (s["tp2"] - s["tp1"]) > 0
            assert s["rr1"] >= S.SMC["min_rr"] - 1e-9
            assert 0 <= s["score"] <= 100
            assert s["position"]["label"] in ("TRADABLE", rk.OUT_OF_BUDGET)
        assert set(r["status"]) == set(S.ENGINES)
    assert found > 0


def test_200_usd_account_budget():
    acc = {"capital": 200.0}
    # Stop EUR/USD de 30 pips : 3,14 $ au lot minimum, sous 4 $ (2 % de 200 $).
    pos = rk.position("EURUSD", 1.08000, 1.07700, account=acc)
    assert pos["tradable"] and pos["budget_usd"] == 4.0
    # Stop or de 10 $ : environ 10,45 $ au lot minimum, au-delà de 4 $.
    assert not rk.position("XAUUSD", 4000, 3990, account=acc)["tradable"]
    # Perte du jour plafonnée à 3 % : 6 $.
    g = rk.DailyGuard(account=acc)
    assert g.allows([-5.0], 0)[0] and not g.allows([-6.0], 0)[0]
