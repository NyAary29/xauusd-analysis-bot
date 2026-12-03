"""Mise en forme et envoi du rapport Telegram (HTML)."""
import os
from html import escape as _escape

import requests


def escape(text, quote=False):
    return _escape(str(text), quote=quote)

MAX_LEN = 4096
ARROW = {1: "▲", -1: "▼", 0: "▬"}


def _arrow(score):
    return ARROW[1 if score >= 15 else -1 if score <= -15 else 0]


def format_market(m):
    if "error" in m:
        return f"<b>{escape(m['label'])}</b>\n⚠️ Analyse indisponible : {escape(m['error'])}"

    lines = [
        f"{m['emoji']} <b>{escape(m['key'])}</b> · {m['price']}"
        + ("" if m["market_open"] else " · 🔒 marché fermé"),
        f"Biais : <b>{escape(m['bias'])}</b> (score {m['score']:+d}/100, "
        f"{m['aligned']}/{m['total_tf']} UT alignées)",
        " | ".join(f"{tf} {_arrow(t['score'])}{t['score']:+d}" for tf, t in m["timeframes"].items()),
        "",
        f"📌 {escape(m['summary'])}",
    ]

    plan = m["plan"]
    lines.append("")
    if "zone" in plan:
        lines += [
            f"🎯 <b>{escape(plan['action'])}</b> (indicatif)",
            f"Zone : {plan['zone'][0]} – {plan['zone'][1]} ({escape(plan['zone_source'])})",
            f"Déclencheur : {escape(plan['trigger'])}",
            f"Invalidation : {plan['stop']}",
            f"Objectifs : {plan['tp1']} (R {plan['rr_tp1']}) · {plan['tp2']} (R {plan['rr_tp2']})",
            f"⏱ {escape(plan['timing'])}",
        ]
    else:
        lines.append(f"🎯 <b>{escape(plan['action'])}</b> : {escape(plan['text'])}")

    res = ", ".join(str(lv["price"]) for lv in m["levels"]["resistances"]) or "—"
    sup = ", ".join(str(lv["price"]) for lv in m["levels"]["supports"]) or "—"
    lines += ["", f"🔺 Résistances : {res}", f"🔻 Supports : {sup}"]

    if m["warnings"]:
        lines.append("")
        lines += [f"⚠️ {escape(w)}" for w in m["warnings"][:4]]
    return "\n".join(lines)


def format_report(report, dashboard_url=""):
    header = f"📊 <b>Analyse horaire</b> · {escape(report['session'])}"
    footer = f"<i>{escape(report['disclaimer'])}</i>"
    if dashboard_url:
        footer = f'<a href="{escape(dashboard_url, quote=True)}">Ouvrir le dashboard</a>\n' + footer
    blocks = [format_market(m) for m in report["markets"].values()]

    combined = "\n\n".join([header, *blocks, footer])
    if len(combined) <= MAX_LEN:
        return [combined]
    # Trop long pour un seul message : un message par marché.
    return [f"{header}\n\n{b}\n\n{footer}"[:MAX_LEN] for b in blocks]


def send_report(report):
    """Envoie le rapport. Retourne None si Telegram n'est pas configuré,
    sinon True/False selon le succès de tous les envois."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram non configuré : rapport généré sans notification.")
        return None

    ok = True
    for text in format_report(report, os.getenv("DASHBOARD_URL", "").strip()):
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                      "disable_web_page_preview": True},
                timeout=20,
            )
        except requests.RequestException as exc:
            print(f"[Telegram] Erreur réseau : {exc}")
            ok = False
            continue
        if not response.ok:
            try:
                description = response.json().get("description", response.text)
            except ValueError:
                description = response.text
            print(f"[Telegram] Échec HTTP {response.status_code} : {description}")
            ok = False
        else:
            print("[Telegram] Message envoyé.")
    return ok
