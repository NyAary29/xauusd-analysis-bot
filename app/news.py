"""Calendrier économique : annonces à fort impact (NFP, CPI, FOMC, BCE…).

Source : flux public hebdomadaire de ForexFactory (sans clé). En cas d'échec
le bot continue sans filtre et le signale dans le log.
"""
from datetime import datetime, timezone

import requests

FEED = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
BEFORE_MIN = 10   # pas de nouveau signal dans les 10 min avant l'annonce…
AFTER_MIN = 15    # … ni dans les 15 min après (pic de volatilité, spread élargi)
WARN_MIN = 60     # dans l'heure autour de l'annonce : signal envoyé avec un avertissement
def _currencies():
    """Devises dont les annonces font bouger chaque marché (l'or réagit à l'USD)."""
    from .config import ALL_MARKETS
    return {k: {c for c in (v.get("base"), v.get("quote")) if c and c != "XAU"} or {"USD"}
            for k, v in ALL_MARKETS.items()}


CURRENCIES = _currencies()


def fetch_events():
    """Annonces à fort impact de la semaine : [{epoch, currency, title}], ou None si indisponible."""
    try:
        r = requests.get(FEED, timeout=15, headers={"User-Agent": "market-analysis-bot"})
        r.raise_for_status()
        raw = r.json()
    except (requests.RequestException, ValueError) as exc:
        print(f"[News] Calendrier indisponible, filtre désactivé : {exc}")
        return None
    events = []
    for e in raw if isinstance(raw, list) else []:
        if str(e.get("impact", "")).lower() != "high":
            continue
        try:
            epoch = int(datetime.fromisoformat(e["date"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
        events.append({"epoch": epoch, "currency": e.get("country", ""), "title": e.get("title", "")})
    print(f"[News] {len(events)} annonces à fort impact cette semaine.")
    return sorted(events, key=lambda x: x["epoch"])


def blocking_event(events, key, now):
    """L'annonce qui interdit un nouveau signal sur ce marché maintenant, sinon None."""
    for e in events or []:
        if e["currency"] in CURRENCIES.get(key, {"USD"}) and \
                e["epoch"] - BEFORE_MIN * 60 <= now <= e["epoch"] + AFTER_MIN * 60:
            return e
    return None


def nearby_event(events, key, now, minutes=WARN_MIN):
    """Annonce proche (sans bloquer) : le signal part avec un avertissement."""
    for e in events or []:
        if e["currency"] in CURRENCIES.get(key, {"USD"}) and abs(e["epoch"] - now) <= minutes * 60:
            return e
    return None


def upcoming(events, key, now, hours=12):
    """Annonces concernant ce marché dans les prochaines heures (pour le rapport)."""
    return [{**e, "at": datetime.fromtimestamp(e["epoch"], timezone.utc).isoformat()}
            for e in events or []
            if e["currency"] in CURRENCIES.get(key, {"USD"}) and now <= e["epoch"] <= now + hours * 3600]
