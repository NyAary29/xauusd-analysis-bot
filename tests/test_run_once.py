"""Reprise de l'analyse quand Deriv ne répond pas."""
import pytest

from app import run_once


@pytest.fixture
def clock(monkeypatch):
    """Horloge simulée : sleep() avance le temps sans attendre."""
    t = {"now": 1000.0}
    monkeypatch.setattr(run_once.time, "time", lambda: t["now"])
    monkeypatch.setattr(run_once.time, "monotonic", lambda: t["now"])
    monkeypatch.setattr(run_once.time, "sleep", lambda s: t.update(now=t["now"] + s))
    return t


def failing(monkeypatch, clock, failures, duration=0):
    calls = []

    def build():
        calls.append(clock["now"])
        clock["now"] += duration
        if len(calls) <= failures:
            raise RuntimeError("Aucun marché n'a pu être analysé.")
        return {"markets": {}}

    monkeypatch.setattr(run_once, "build_report", build)
    return calls


def test_retry_after_outage_uses_fresh_time(monkeypatch, clock):
    calls = failing(monkeypatch, clock, failures=1)
    report, now = run_once.build_report_with_retry()
    assert report == {"markets": {}}
    assert len(calls) == 2
    assert now == 1030


def test_lasting_outage_still_fails(monkeypatch, clock):
    calls = failing(monkeypatch, clock, failures=99)
    with pytest.raises(RuntimeError):
        run_once.build_report_with_retry()
    assert len(calls) == 3


def test_no_retry_beyond_budget(monkeypatch, clock):
    calls = failing(monkeypatch, clock, failures=99, duration=290)
    with pytest.raises(RuntimeError):
        run_once.build_report_with_retry()
    assert len(calls) == 1
