"""Reprise de l'analyse quand Deriv ne répond pas."""
import json
from datetime import datetime, timezone

import pytest

from app import run_once
from app.market_data import DerivUnavailable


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


def _outage(monkeypatch, tmp_path, clock, age, error):
    """Analyse impossible, dernière analyse publiée il y a `age` secondes."""
    clock["now"] = 1_800_000_000.0
    monkeypatch.setattr(run_once, "OUT", tmp_path)
    monkeypatch.setattr(run_once, "LATEST", tmp_path / "latest.json")
    created = datetime.fromtimestamp(clock["now"] - age, timezone.utc).isoformat()
    (tmp_path / "latest.json").write_text(json.dumps({"created_at": created}))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))

    def build():
        raise error

    monkeypatch.setattr(run_once, "build_report", build)


def test_short_deriv_outage_skips_the_run(monkeypatch, tmp_path, clock):
    _outage(monkeypatch, tmp_path, clock, 15 * 60, DerivUnavailable("The request timed out."))
    run_once.main()
    assert (tmp_path / "out").read_text() == "analyzed=false\n"


def test_long_deriv_outage_fails(monkeypatch, tmp_path, clock):
    _outage(monkeypatch, tmp_path, clock, 3 * 3600, DerivUnavailable("The request timed out."))
    with pytest.raises(DerivUnavailable):
        run_once.main()


def test_bug_is_never_reported_as_an_outage(monkeypatch, tmp_path, clock):
    _outage(monkeypatch, tmp_path, clock, 15 * 60, RuntimeError("Aucun marché n'a pu être analysé."))
    with pytest.raises(RuntimeError):
        run_once.main()
