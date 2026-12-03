import json
import os
from pathlib import Path
import requests
from .analysis import build_report

OUT = Path("docs/data")
OUT.mkdir(parents=True, exist_ok=True)
LATEST = OUT / "latest.json"
HISTORY = OUT / "history.json"

def send_telegram(report):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram non configuré : rapport généré sans notification.")
        return
    t = report["timeframes"]
    msg = (
        f"📊 XAUUSD — Analyse horaire\\n"
        f"Instrument Deriv : {report['symbol']}\\n"
        f"Biais : {report['bias']}\\n"
        f"{report['conclusion']}\\n\\n"
        f"H4 : {t['H4']['trend']} | RSI {t['H4']['rsi14']}\\n"
        f"H1 : {t['H1']['trend']} | RSI {t['H1']['rsi14']}\\n"
        f"M15 : {t['M15']['trend']} | RSI {t['M15']['rsi14']}\\n"
        f"M5 : {t['M5']['trend']} | RSI {t['M5']['rsi14']}\\n\\n"
        f"Prix H1 : {t['H1']['price']}\\n"
        f"Structure M15 : {t['M15']['structure']}\\n"
        f"FVG M15 : {t['M15']['fvg']}\\n\\n"
        f"⚠️ {report['disclaimer']}"
    )
    response = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": msg},
        timeout=20
    )
    response.raise_for_status()

def main():
    report = build_report()
    LATEST.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    history = []
    if HISTORY.exists():
        try:
            history = json.loads(HISTORY.read_text(encoding="utf-8"))
        except Exception:
            history = []
    history.insert(0, report)
    HISTORY.write_text(json.dumps(history[:168], ensure_ascii=False, indent=2), encoding="utf-8")
    send_telegram(report)
    print(json.dumps({"symbol": report["symbol"], "bias": report["bias"], "created_at": report["created_at"]}))

if __name__ == "__main__":
    main()
