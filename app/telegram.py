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


def format_market_short(m):
    """Une ligne ou deux pour un marché sans plan d'entrée."""
    d = m["decimals"]
    tfs = " ".join(f"{tf}{_arrow(t['score'])}" for tf, t in m["timeframes"].items())
    line = (f"{m['emoji']} <b>{escape(m['key'])}</b> {px(m['price'], d)} · {escape(m['bias'])} "
            f"({m['score']:+d}) · {tfs}" + ("" if m["market_open"] else " · 🔒"))
    plan = m.get("plan", {})
    if plan.get("kind") == "range":
        line += (f"\n   ↔️ Range {px(plan['range'][0], d)} – {px(plan['range'][1], d)} : "
                 f"vente vers {px(plan['sell_zone'][0], d)}+, achat vers {px(plan['buy_zone'][1], d)}-")
    events = m.get("events") or []
    if events:
        e = events[0]
        line += f"\n   📅 {mg_time(e['at'], False)} {escape(e['currency'])} : {escape(e['title'])}"
    return line


def format_market(m):
    if "error" in m:
        return f"<b>{escape(m['label'])}</b>\n⚠️ Analyse indisponible : {escape(m['error'])}"
    if "zone" not in m.get("plan", {}):
        return format_market_short(m)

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
    markets = list(report["markets"].values())
    # Marchés avec un plan d'entrée d'abord (détaillés), puis les autres en bref.
    with_plan = [m for m in markets if "zone" in m.get("plan", {})]
    others = [m for m in markets if m not in with_plan]
    blocks = [format_market(m) for m in with_plan]
    if others:
        blocks.append("<b>Sans setup pour l'instant</b>\n" + "\n".join(format_market(m) for m in others))

    # Regroupe les blocs dans le moins de messages possible (limite Telegram 4096).
    messages, current = [], header
    for b in blocks:
        if len(current) + len(b) + 2 > MAX_LEN - len(footer) - 2:
            messages.append(current)
            current = b
        else:
            current += "\n\n" + b
    messages.append(f"{current}\n\n{footer}")
    return [msg[:MAX_LEN] for msg in messages]


MG_OFFSET = timedelta(hours=3)  # Madagascar = UTC+3


def mg_time(iso_str, with_date=True):
    dt = datetime.fromisoformat(iso_str) + MG_OFFSET
    return dt.strftime("%d/%m/%Y %H:%M" if with_date else "%H:%M")


def _usd(x):
    return f"{x:.2f} $"


def _pips(s, a, b):
    pip = s.get("pip")
    return f"{abs(a - b) / pip:.0f} pips" if pip else f"{abs(a - b):.{s['decimals']}f}"


EXIT_TEXT = {
    "partial": ("fermer 50 % et monter le SL à l'entrée", "reste de la position"),
    "tp1": ("fermer toute la position", None),
    "tp2": ("monter le SL à l'entrée, garder la position", "fermer toute la position"),
}


def format_signal(s):
    icon = "🟢" if s["direction"] > 0 else "🔴"
    d = s["decimals"]
    above = "au-dessus" if s["direction"] > 0 else "en dessous"
    at_tp1, at_tp2 = EXIT_TEXT.get(s.get("exit", "partial"), EXIT_TEXT["partial"])
    lines = [
        f"🚨 <b>SIGNAL {s['side']} · {escape(s['market'])}</b> {icon}"
        + {"range": " · ↔️ range", "retournement": " · 🔄 retournement"}.get(s.get("kind"), " · 📈 tendance"),
        "",
        f"💰 <b>Entrée : {px(s['entry'], d)}</b> (au marché)",
    ]
    if s.get("max_entry") is not None:
        lines.append(f"⛔ Ne pas entrer si le prix est {above} de <b>{px(s['max_entry'], d)}</b>")
    if s.get("news_warning"):
        lines.append(f"⚠️ <b>{escape(s['news_warning'])}</b>")
    lines += [
        f"🕒 {mg_time(s['created_at'])} (Madagascar) · valable jusqu'à {mg_time(s['valid_until'], False)}",
        "",
        f"🛑 <b>SL : {px(s['sl'], d)}</b> ({_pips(s, s['entry'], s['sl'])})",
        f"🎯 <b>TP1 : {px(s['tp1'], d)}</b> ({_pips(s, s['tp1'], s['entry'])} · {s['rr1']} R) → {at_tp1}",
    ]
    if at_tp2:
        lines.append(f"🎯 <b>TP2 : {px(s['tp2'], d)}</b> ({_pips(s, s['tp2'], s['entry'])} · {s['rr2']} R) → {at_tp2}")
    v = s.get("per_001")
    if v:
        lines += ["", f"📦 Pour 0.01 lot : SL <b>-{_usd(v['sl'])}</b> · TP1 <b>+{_usd(v['tp1'])}</b>"
                  + (f" · TP2 +{_usd(v['tp2'])}" if at_tp2 else "")
                  + " (à multiplier selon ton lot)"]
    lines += [
        "",
        f"📌 Confirmation : {escape(s['confirmation'])}",
        f"📊 Biais : {escape(s['bias'])} (score {s['score']:+d}) · zone {px(s['zone'][0], d)} – {px(s['zone'][1], d)}",
        "",
        "<i>Signal automatique, pas un conseil en investissement. Vérifie le prix sur MT5 avant d'entrer.</i>",
    ]
    return "\n".join(lines)


EVENT_TEXT = {
    "tp1": "🎯 TP1 atteint : sécurise 50 % et remonte le SL au prix d'entrée.",
    "tp1_full": "🎯 TP1 atteint : ferme toute la position, trade terminé.",
    "tp1_be": "🎯 TP1 atteint : monte le SL au prix d'entrée et laisse courir vers le TP2.",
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
        pips = s.get("result_pips")
        lines.append(f"Résultat : <b>{s['result_r']:+} R</b>"
                     + (f" ({pips:+.0f} pips)" if pips is not None else ""))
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
