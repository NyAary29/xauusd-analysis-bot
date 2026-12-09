"""Tests des images Telegram (sans réseau)."""
import json
from pathlib import Path

import pandas as pd

from app import charts, run_once, telegram
from app import signals as sig

PNG = b"\x89PNG"


def latest_report():
    return json.loads(Path("docs/data/latest.json").read_text(encoding="utf-8"))


def m15_frame(start, n=120, price=1.0850):
    rows = []
    for i in range(n):
        o = price + 0.0002 * ((i % 7) - 3)
        c = o + 0.0001 * (1 if i % 2 else -1)
        rows.append({"epoch": start + 900 * i, "open": o, "high": max(o, c) + 0.0001,
                     "low": min(o, c) - 0.0001, "close": c})
    return pd.DataFrame(rows)


def signal(tradable):
    entry, sl = (1.08500, 1.08480) if tradable else (1.08500, 1.08400)
    s = {"market": "EURUSD", "direction": 1, "decimals": 5, "entry": entry, "sl": sl, "tp1": 1.08560,
         "tp2": 1.08600, "rr1": 2.0, "rr2": 3.0, "zone": [1.08490, 1.08510], "confirmation": "test",
         "created_epoch": 1_796_800_000}
    s["risk_check"] = sig._risk_check("EURUSD", entry, sl, s["tp1"], s["tp2"], "tp2", None)
    return s


def test_report_chart_is_png():
    img = charts.report_chart(latest_report())
    assert img.startswith(PNG) and len(img) > 10_000


def test_report_chart_skips_markets_in_error():
    rep = latest_report()
    key = next(iter(rep["markets"]))
    rep["markets"][key] = {"key": key, "error": "indisponible"}
    assert charts.report_chart(rep).startswith(PNG)
    rep["markets"] = {k: {"key": k, "error": "x"} for k in rep["markets"]}
    assert charts.report_chart(rep) is None


def test_signal_chart_out_of_budget_and_tradable():
    for tradable in (True, False):
        s = signal(tradable)
        assert s["risk_check"]["tradable"] is tradable
        img = charts.signal_chart(s, m15_frame(s["created_epoch"] - 900 * 120))
        assert img.startswith(PNG)


def test_signal_chart_uses_only_closed_candles():
    s = signal(True)
    df = m15_frame(s["created_epoch"] + 900)          # rien n'est clôturé au moment du signal
    assert charts.signal_chart(s, df) is None


def test_chart_failure_never_blocks_messages(capsys):
    def boom(_):
        raise ValueError("cassé")
    assert run_once.chart_or_none(boom, {}) is None
    assert run_once.chart_or_none(charts.signal_chart, {}, None) is None
    assert "Graphique non généré" in capsys.readouterr().out


def test_send_texts_sends_photos_in_order(monkeypatch):
    calls = []

    class Resp:
        ok = True

    def post(url, **kw):
        calls.append((url.rsplit("/", 1)[1], kw))
        return Resp()

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(telegram.requests, "post", post)
    assert telegram.send_texts(["texte", telegram.photo(b"img", "x" * 2000)]) is True
    assert [c[0] for c in calls] == ["sendMessage", "sendPhoto"]
    kw = calls[1][1]
    assert kw["files"]["photo"][1] == b"img"
    assert len(kw["data"]["caption"]) == telegram.PHOTO_CAPTION_LEN
