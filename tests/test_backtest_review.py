"""Bilan backtest-expert : conversion R → % du compte et verdict de la skill."""
import pytest

from app import backtest_review as br


def test_metrics_from_r_values():
    m = br.metrics([2.0, -1.0, -1.0, 3.0, -1.0], risk_pct=1.0)
    assert m["total_trades"] == 5
    assert m["win_rate"] == pytest.approx(40)
    assert m["avg_win_pct"] == pytest.approx(2.5)
    assert m["avg_loss_pct"] == pytest.approx(1.0)
    # Somme des R : 2, 1, 0, 3, 2 → plus forte baisse 2 R depuis le sommet de 2.
    assert m["max_drawdown_pct"] == pytest.approx(2.0)


def test_short_backtest_needs_validation():
    trades = [{"market": "XAUUSD", "entry": 4000, "sl": 3990, "r": r}
              for r in [2.0, -1.0] * 30]
    res = br.review(trades, days=180, slippage_tested=True)
    assert res["decision"] == "VALIDATION_REQUIRED"
    assert "short_test_period" in res["blocking_reasons"]


def test_too_few_trades_not_evaluable():
    res = br.review([{"market": "XAUUSD", "entry": 4000, "sl": 3990, "r": 1.0}],
                    days=3, slippage_tested=False)
    assert res["decision"] == "NOT_EVALUABLE"


def test_budget_share_counts_min_lot_risk():
    # Or : stop de 0,10 $ → ~0,55 $ de risque à 0,01 lot (spread compris) ; stop de 10 $ → ~10,5 $.
    trades = [{"market": "XAUUSD", "entry": 4000, "sl": 3999.9},
              {"market": "XAUUSD", "entry": 4000, "sl": 3990}]
    assert br.budget_share(trades, account={"capital": 30.0}, exit_mode="tp2") == {"checked": 2, "tradable": 1}
    # Sortie partielle : 2 x 0.01 lot, donc 1,10 $ pour le premier trade, hors budget.
    assert br.budget_share(trades, account={"capital": 30.0}, exit_mode="partial") == {"checked": 2, "tradable": 0}
