"""Mise en forme et envoi du rapport Telegram (HTML)."""
import os
from datetime import datetime, timedelta
from html import escape as _escape

import requests


def escape(text, quote=False):
    return _escape(str(text), quote=quote)

MAX_LEN = 4096
ARROW = {1: "▲", -1: "▼", 0: "▬"}


def px(value, decimals):
    """Prix affiché avec toutes ses décimales (1.08400 et non 1.084)."""
    return "—" if value is None else f"{float(value):.{decimals}f}"


def _arrow(score):
    return ARROW[1 if score >= 15 else -1 if score <= -15 else 0]


def format_market(m):
    if "error" in m:
        return f"<b>{escape(m['label'])}</b>\n⚠️ Analyse indisponible : {escape(m['error'])}"

    d = m["decimals"]
    lines = [
        f"{m['emoji']} <b>{escape(m['key'])}</b> · {px(m['price'], d)}"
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
            f"Zone : {px(plan['zone'][0], d)} – {px(plan['zone'][1], d)} ({escape(plan['zone_source'])})",
            f"Déclencheur : {escape(plan['trigger'])}",
            f"Invalidation : {px(plan['stop'], d)}",
            f"Objectifs : {px(plan['tp1'], d)} (R {plan['rr_tp1']}) · {px(plan['tp2'], d)} (R {plan['rr_tp2']})",
            f"⏱ {escape(plan['timing'])}",
        ]
    else:
        lines.append(f"🎯 <b>{escape(plan['action'])}</b> : {escape(plan['text'])}")

    if m.get("signal_status"):
        lines.append(f"🔔 Signal : {escape(m['signal_status'])}")
    for e in (m.get("events") or [])[:3]:
        lines.append(f"📅 {mg_time(e['at'], False)} · annonce {escape(e['currency'])} : {escape(e['title'])}")

    res = ", ".join(px(lv["price"], d) for lv in m["levels"]["resistances"]) or "—"
    sup = ", ".join(px(lv["price"], d) for lv in m["levels"]["supports"]) or "—"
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


MG_OFFSET = timedelta(hours=3)  # Madagascar = UTC+3


def mg_time(iso_str, with_date=True):
    dt = datetime.fromisoformat(iso_str) + MG_OFFSET
    return dt.strftime("%d/%m/%Y %H:%M" if with_date else "%H:%M")


def _dist(s, a, b):
    """Écart entre deux prix, en points et en pips."""
    diff = abs(a - b)
    pip = s.get("pip")
    txt = f"{diff:.{s['decimals']}f}"
    return f"{txt} soit {diff / pip:.0f} pips" if pip else txt


def _usd(x):
    return f"{x:.2f} $"


def format_signal(s):
    icon = "🟢" if s["direction"] > 0 else "🔴"
    d = s["decimals"]
    mo = s.get("money") or {}
    demo = mo.get("mode") == "demo"
    above = "au-dessus" if s["direction"] > 0 else "en dessous"
    lines = [
        f"🚨 <b>SIGNAL {s['side']} · {escape(s['market'])}</b> {icon}"
        + (" · 🧪 <b>DÉMO</b>" if demo else " · 💵 RÉEL"),
    ]
    if demo:
        lines.append(f"<i>Trop gros pour ton capital de {mo['capital']:.0f} $ : même au lot minimum, le SL "
                     f"coûterait {_usd(mo['loss_sl'])}. À suivre sur ton compte démo Deriv uniquement. "
                     f"Il faudrait environ {mo['capital_needed']:.0f} $ pour prendre ce trade "
                     f"en réel avec ta limite de risque.</i>")
    lines += [
        "",
        f"💰 <b>Prix d'entrée : {px(s['entry'], d)}</b> (au marché)",
    ]
    if s.get("max_entry") is not None:
        lines.append(f"⛔ Ne pas entrer si le prix est {above} de <b>{px(s['max_entry'], d)}</b> "
                     f"(le TP1 ne vaudrait plus le risque)")
    lines += [
        f"🕒 Signal : <b>{mg_time(s['created_at'])}</b> (heure de Madagascar)",
        f"⌛ Valable jusqu'à {mg_time(s['valid_until'], False)}",
    ]
    if mo:
        lines += ["", f"📦 <b>Lot : {mo['lot']:.2f}</b> (Deriv MT5)"]
    lines += [
        "",
        f"🛑 <b>SL : {px(s['sl'], d)}</b> ({_dist(s, s['entry'], s['sl'])})"
        + (f" → perte <b>-{_usd(mo['loss_sl'])}</b>" if mo else ""),
    ]
    if mo and mo.get("full_exit"):
        lines.append(f"🎯 <b>TP : {px(s['tp1'], d)}</b> ({s['rr1']} R)"
                     f" → gain <b>+{_usd(mo['gain_tp1'])}</b> · fermer toute la position")
    else:
        lines.append(f"🎯 <b>TP1 : {px(s['tp1'], d)}</b> ({s['rr1']} R)"
                     + (f" → +{_usd(mo['gain_tp1'])}" if mo else "")
                     + " · fermer 50 % et monter le SL à l'entrée")
        lines.append(f"🎯 <b>TP2 : {px(s['tp2'], d)}</b> ({s['rr2']} R)"
                     + (f" → +{_usd(mo['gain_tp2'])}" if mo else ""))

    if mo:
        lines.append("")
        lines.append(f"💼 Capital {mo['capital']:.0f} $ · risque de ce trade : {mo['risk_pct']} % "
                     f"(max {mo['max_loss']:.2f} $)")

    lines += [
        "",
        f"📌 Confirmation : {escape(s['confirmation'])}",
        f"📊 Biais : {escape(s['bias'])} (score {s['score']:+d}) · zone {px(s['zone'][0], d)} – {px(s['zone'][1], d)}",
        "",
        "<i>Signal automatique et indicatif, pas un conseil en investissement. "
        "Vérifie le prix sur MT5 avant d'entrer.</i>",
    ]
    return "\n".join(lines)


EVENT_TEXT = {
    "tp1": "🎯 TP1 atteint : sécurise 50 % et remonte le SL au prix d'entrée.",
    "tp1_full": "🎯 TP atteint : ferme toute la position, trade terminé.",
    "tp2": "🏆 TP2 atteint : trade terminé.",
    "be": "↩️ Retour au prix d'entrée après le TP1 : trade terminé sans perte sur le reste.",
    "sl": "🛑 Stop loss touché : trade terminé.",
    "timeout": "⏹ Trade ouvert depuis 72 h : clôturé au prix du marché.",
}


def format_event(s, event):
    lines = [
        f"{s['emoji']} <b>Suivi {s['side'].lower()} {escape(s['market'])}</b> "
        f"(entrée {px(s['entry'], s['decimals'])} le {mg_time(s['created_at'])})",
        EVENT_TEXT[event],
    ]
    if s.get("result_r") is not None:
        usd = s.get("result_usd")
        lines.append(f"Résultat : <b>{s['result_r']:+} R</b>"
                     + (f" soit <b>{usd:+.2f} $</b>" if usd is not None else ""))
    return "\n".join(lines)


def send_texts(texts):
    """Envoie des messages. Retourne None si Telegram n'est pas configuré,
    sinon True/False selon le succès de tous les envois."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram non configuré : aucun message envoyé.")
        return None

    ok = True
    for text in texts:
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text[:MAX_LEN], "parse_mode": "HTML",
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
