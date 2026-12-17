"""Un passage du bot : analyse, signaux, suivi, rapport horaire et données du dashboard.

Le workflow tourne toutes les 15 minutes. Les signaux et leur suivi sont
envoyés dès qu'ils apparaissent ; le rapport complet n'est envoyé qu'une fois
par heure (ou à chaque lancement manuel, FORCE_REPORT=true).
"""
import json
import os
import time
from datetime import datetime
from pathlib import Path

from . import charts
from . import news
from . import shadow
from . import signals as sig
from .analysis import build_report
from .config import HISTORY_SIZE
from .market_data import DerivUnavailable
from .telegram import format_event, format_report, format_signal, photo, send_texts

OUT = Path("docs/data")
LATEST = OUT / "latest.json"
HISTORY = OUT / "history.json"
SIGNALS = OUT / "signals.json"
REPORT_EVERY_MIN = 55
# Panne passagère de Deriv (aucun marché analysé) : pauses avant de relancer l'analyse
# complète, sans nouvel essai au-delà du budget (le job GitHub est coupé à 12 min).
RETRY_WAITS = (30, 60)
RETRY_BUDGET = 240
# Deriv toujours en panne après ces essais : le passage est sauté (avertissement, job vert),
# le suivant reprend 15 min plus tard. Au-delà de ce délai sans analyse réussie, le job
# échoue (rouge) : ce n'est plus une panne passagère.
OUTAGE_TOLERANCE = 2 * 3600


def read_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


def write_json(path, data, compact=False):
    kwargs = {"separators": (",", ":")} if compact else {"indent": 1}
    path.write_text(json.dumps(data, ensure_ascii=False, **kwargs), encoding="utf-8")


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


def report_is_due(state, now):
    if os.getenv("FORCE_REPORT", "").lower() == "true":
        return True
    last = state.get("last_report_at")
    if not last:
        return True
    return now - datetime.fromisoformat(last).timestamp() >= REPORT_EVERY_MIN * 60


def chart_or_none(fn, *args):
    """Image de l'analyse, ou None : un graphique raté ne bloque jamais les messages texte."""
    try:
        return fn(*args) if all(a is not None for a in args) else None
    except Exception as exc:
        print(f"::warning::Graphique non généré : {type(exc).__name__}: {exc}")
        return None


def build_report_with_retry():
    """(rapport, heure de l'analyse). L'heure est reprise à chaque essai : elle sert à
    savoir quelles bougies sont clôturées et doit correspondre aux données reçues."""
    start = time.monotonic()
    for wait in (*RETRY_WAITS, None):
        now = int(time.time())
        try:
            return build_report(), now
        except RuntimeError as exc:
            if wait is None or time.monotonic() - start + wait > RETRY_BUDGET:
                raise
            print(f"::warning::{exc} Nouvel essai complet dans {wait}s.")
            time.sleep(wait)


def outage_is_tolerated(now):
    """Vrai si la dernière analyse publiée date de moins de OUTAGE_TOLERANCE."""
    try:
        last = datetime.fromisoformat(read_json(LATEST, {})["created_at"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return False
    return now - last < OUTAGE_TOLERANCE


def set_output(name, value):
    """Sortie d'étape GitHub Actions (sans effet en local)."""
    path = os.getenv("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        report, now = build_report_with_retry()
    except DerivUnavailable as exc:
        if not outage_is_tolerated(time.time()):
            raise
        print(f"::warning::Deriv est en panne, passage sauté sans nouvelle analyse. {exc}")
        set_output("analyzed", "false")
        return
    set_output("analyzed", "true")

    events = news.fetch_events()
    for key, m in report["markets"].items():
        if "error" not in m:
            m["news_block"] = news.blocking_event(events, key, now)
            m["news_near"] = news.nearby_event(events, key, now)
            m["events"] = news.upcoming(events, key, now)
    report["news_filter"] = events is not None
    # Cours USD/devise (USD/JPY…) pour convertir en $ la valeur des paires croisées.
    usd_rates = {k[3:]: m["price"] for k, m in report["markets"].items()
                 if "error" not in m and k.startswith("USD")}
    for m in report["markets"].values():
        m["usd_rates"] = usd_rates

    state = read_json(SIGNALS, {})
    signals = state.get("signals", [])
    messages = []

    # 1) Suivi des signaux ouverts, puis détection de nouveaux signaux.
    for key, m in report["markets"].items():
        m5 = m.pop("_m5", None)
        if "error" in m:
            continue
        for s in signals:
            if s["market"] == key and s["status"] in sig.OPEN_STATES and m5 is not None:
                for event in sig.track(s, m5, now):
                    print(f"[Signal] {s['id']} : {event}")
                    messages.append(format_event(s, event))
        new, status = sig.detect(m, now, signals)
        m["signal_status"] = status
        if new:
            print(f"[Signal] Nouveau signal {new['side']} {key} à {new['entry']}")
            signals.insert(0, new)
            img = chart_or_none(charts.signal_chart, new, (m.get("_frames") or {}).get("M15"))
            if img:
                messages.insert(0, photo(img, f"📈 {new['side']} {key} · M15 : zone, entrée, SL et TP"))
            messages.insert(0, format_signal(new))
        else:
            print(f"[Signal] {key} : {status}")

    # 1 bis) Test discret ICT/SMC : enregistré à part, sans message ni effet sur ce qui précède.
    shadow.run(report, now)
    for m in report["markets"].values():
        m.pop("_frames", None)

    # 2) Rapport complet et historique : une fois par heure.
    due = report_is_due(state, now)
    any_open = any(m.get("market_open") for m in report["markets"].values())
    if due:
        history = [h for h in read_json(HISTORY, []) if isinstance(h, dict) and "markets" in h]
        history.insert(0, history_entry(report))
        write_json(HISTORY, history[:HISTORY_SIZE])
        state["last_report_at"] = report["created_at"]
        if any_open:
            messages += format_report(report, os.getenv("DASHBOARD_URL", "").strip())
            img = chart_or_none(charts.report_chart, report)
            if img:
                messages.append(photo(img, "📊 Graphiques H1 · " + " & ".join(report["markets"])))
        else:
            print("[Telegram] Tous les marchés sont fermés : pas de rapport.")

    signals = sig.trim(signals)
    state["signals"] = signals
    state["stats"] = sig.stats(signals)
    write_json(SIGNALS, state)
    write_json(LATEST, report, compact=True)

    sent = send_texts(messages) if messages else None
    print(json.dumps({k: m.get("bias", m.get("error")) for k, m in report["markets"].items()},
                     ensure_ascii=False))
    if sent is False:
        # Signale l'échec dans GitHub Actions sans bloquer la publication des données.
        print("::warning::Notification Telegram non envoyée (voir le message [Telegram] ci-dessus).")


if __name__ == "__main__":
    main()
