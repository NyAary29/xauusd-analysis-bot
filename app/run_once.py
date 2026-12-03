import json
from pathlib import Path

from .analysis import build_report
from .config import HISTORY_SIZE
from .telegram import send_report

OUT = Path("docs/data")
LATEST = OUT / "latest.json"
HISTORY = OUT / "history.json"


def history_entry(report):
    """Version compacte du rapport pour l'historique du dashboard."""
    return {
        "created_at": report["created_at"],
        "markets": {
            key: ({"error": m["error"]} if "error" in m else {
                "price": m["price"], "score": m["score"], "bias": m["bias"],
                "aligned": m["aligned"], "market_open": m["market_open"],
            })
            for key, m in report["markets"].items()
        },
    }


def load_history():
    if not HISTORY.exists():
        return []
    try:
        data = json.loads(HISTORY.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    # Les entrées de l'ancien format (XAUUSD seul) sont abandonnées.
    return [h for h in data if isinstance(h, dict) and "markets" in h]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = build_report()
    LATEST.write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    history = load_history()
    history.insert(0, history_entry(report))
    HISTORY.write_text(json.dumps(history[:HISTORY_SIZE], ensure_ascii=False, indent=1), encoding="utf-8")

    markets = report["markets"].values()
    if not any(m.get("market_open") for m in markets):
        print("[Telegram] Tous les marchés sont fermés : pas de notification.")
        sent = None
    else:
        sent = send_report(report)

    print(json.dumps({k: m.get("bias", m.get("error")) for k, m in report["markets"].items()},
                     ensure_ascii=False))
    if sent is False:
        # Signale l'échec dans GitHub Actions sans bloquer la publication des données.
        print("::warning::Notification Telegram non envoyée (voir le message [Telegram] ci-dessus).")


if __name__ == "__main__":
    main()
