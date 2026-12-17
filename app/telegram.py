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
    "partial": ("la 1re position se ferme : monte le SL de la 2e au prix d'entrée", "la 2e position se ferme"),
    "tp1": ("fermer toute la position", None),
    "tp2": ("monter le SL à l'entrée, garder la position", "fermer toute la position"),
}

# Nom MT5 de l'ordre et explication, selon le type et le sens.
ORDER_TYPES = {
    ("market", 1): ("Buy", "exécution au marché : achat immédiat au prix actuel"),
    ("market", -1): ("Sell", "exécution au marché : vente immédiate au prix actuel"),
    ("limit", 1): ("Buy Limit", "ordre en attente : achat si le prix redescend jusqu'au prix indiqué"),
    ("limit", -1): ("Sell Limit", "ordre en attente : vente si le prix remonte jusqu'au prix indiqué"),
    ("stop", 1): ("Buy Stop", "ordre en attente : achat si le prix monte jusqu'au prix indiqué"),
    ("stop", -1): ("Sell Stop", "ordre en attente : vente si le prix descend jusqu'au prix indiqué"),
}
KIND_TEXT = {"range": "↔️ range", "retournement": "🔄 retournement",
             "scalp": "⚡ scalping", "cassure": "💥 cassure", "rsi": "📉 RSI"}


def _money(s, key, sign):
    v = s.get("per_001")
    return f" · {sign}{_usd(v[key])} / 0.01 lot" if v else ""


def format_risk(s):
    """Bloc RISQUE RÉEL en tête du signal (compte de référence de config.ACCOUNT)."""
    r = s.get("risk_check")
    if not r:
        return []
    d = s["decimals"]
    n = 2 if r["min_lot"] > 0.015 else 1
    lots = f"{r['lot']:.2f}" + (f" ({n} × {r['lot'] / n:.2f})" if n > 1 and r["lot"] else "")
    lines = [""]
    if not r["tradable"]:
        lines += [f"⛔⛔ <b>{escape(r['label'])}</b> ⛔⛔",
                  "<i>Signal affiché pour observation et apprentissage seulement.</i>"]
    else:
        lines.append(f"✅ <b>Compatible avec le compte de {r['capital']:g} $</b>")
    lines += [
        f"💰 <b>RISQUE RÉEL (compte de {r['capital']:g} $)</b>",
        f"• Distance du SL : {_pips(s, s['entry'], s['sl'])} ({px(abs(s['entry'] - s['sl']), d)})"
        f" + spread estimé {px(r['spread'], d)}",
    ]
    if r["tradable"]:
        lines.append(f"• Lot à utiliser : <b>{lots}</b>")
        lines.append(f"• Perte si SL touché : <b>{_usd(r['risk_usd'])}</b> soit <b>{r['risk_pct']:g} %</b> du capital")
    else:
        lines.append(f"• Lot minimum : {r['min_lot']:.2f}" + (f" ({n} × 0.01, sortie partielle)" if n > 1 else "")
                     + " · aucun lot possible dans le budget")
        lines.append(f"• Perte si SL touché au lot minimum : <b>{_usd(r['risk_at_min_lot_usd'])}</b> soit "
                     f"<b>{r['risk_at_min_lot_pct']:g} %</b> du capital (limite : {_usd(r['budget_usd'])}, 2 %)")
    lines.append(f"• Capital nécessaire : {r['capital_needed_2pct']:,.0f} $ (risque 2 %) · "
                 f"{r['capital_needed_1pct']:,.0f} $ (risque 1 %)".replace(",", " "))
    return lines


def format_signal(s):
    icon = "🟢" if s["direction"] > 0 else "🔴"
    d = s["decimals"]
    sgn = s["direction"]
    order = s.get("order_type", "market")
    name, how = ORDER_TYPES[(order, sgn)]
    pending = order != "market"
    exit_mode = s.get("exit", "partial")
    at_tp1, at_tp2 = EXIT_TEXT.get(exit_mode, EXIT_TEXT["partial"])
    # TP à saisir dans MT5 : en sortie partielle, deux positions de même taille.
    order_tp = s["tp1"] if exit_mode == "tp1" else s["tp2"]
    sep = "━━━━━━━━━━━━━━━━"

    lines = [
        f"🚨 <b>SIGNAL {s['side']} · {escape(s['market'])}</b> {icon} · "
        + KIND_TEXT.get(s.get("kind"), "📈 tendance"),
        f"🕒 {mg_time(s['created_at'])} (heure de Madagascar)",
    ]
    lines += format_risk(s)
    lines += [
        sep,
        "📝 <b>ORDRE À PASSER (MT5)</b>",
        f"• Symbole : <b>{escape(s['market'])}</b>",
        f"• Type : <b>{name}</b>",
        f"   <i>{how}</i>",
        f"• Prix : <b>{px(s['entry'], d)}</b>" + ("" if pending else " (prix du marché au signal)"),
        f"• Stop Loss : <b>{px(s['sl'], d)}</b> ({_pips(s, s['entry'], s['sl'])}{_money(s, 'sl', '-')})",
    ]
    if exit_mode == "partial" and s["tp2"] != s["tp1"]:
        lines += [
            f"• Take Profit : <b>{px(s['tp1'], d)}</b> et <b>{px(s['tp2'], d)}</b>",
            "   <i>ouvre 2 positions de même taille : l'une avec TP1, l'autre avec TP2</i>",
        ]
    else:
        lines.append(f"• Take Profit : <b>{px(order_tp, d)}</b>")
    if pending:
        lines.append(f"• Expiration : <b>Spécifiée · {mg_time(s['valid_until'])}</b>")
    else:
        lines.append(f"• Expiration : aucune (ordre au marché) · signal valable jusqu'à "
                     f"<b>{mg_time(s['valid_until'], False)}</b>")

    # Conditions d'entrée : protège d'une notification lue en retard.
    above = "au-dessus" if sgn > 0 else "en dessous"
    lines += ["", "⚠️ <b>CONDITIONS D'ENTRÉE</b>"]
    if not pending and s.get("max_entry") is not None:
        limit_name = "Buy Limit" if sgn > 0 else "Sell Limit"
        lines += [
            f"• ⛔ Ne pas entrer au marché si le prix est {above} de <b>{px(s['max_entry'], d)}</b>",
            f"• 🔁 Prix déjà parti ? Place plutôt un <b>{limit_name}</b> à <b>{px(s['entry'], d)}</b>, "
            f"même SL et TP, expiration <b>{mg_time(s['valid_until'], False)}</b>",
        ]
    lines.append(f"• ⏳ Après {mg_time(s['valid_until'], False)} sans entrée : signal annulé"
                 + (" (l'ordre expire tout seul)" if pending else ", ne rien faire"))
    if s.get("news_warning"):
        lines.append(f"• 📰 <b>{escape(s['news_warning'])}</b>")

    lines += [
        "",
        "🎯 <b>GESTION DU TRADE</b>",
        f"• TP1 {px(s['tp1'], d)} ({_pips(s, s['tp1'], s['entry'])} · {s['rr1']} R"
        f"{_money(s, 'tp1', '+')}) → {at_tp1}",
    ]
    if at_tp2:
        lines.append(f"• TP2 {px(s['tp2'], d)} ({_pips(s, s['tp2'], s['entry'])} · {s['rr2']} R"
                     f"{_money(s, 'tp2', '+')}) → {at_tp2}")
    lines.append(f"• SL {px(s['sl'], d)} → perte de 1 R, trade terminé")
    lines.append(f"• ⏹ Toujours ouvert après {s.get('max_hours', 72)} h : fermer au prix du marché")
    if s.get("per_001"):
        lines.append("<i>Montants pour 0.01 lot : à multiplier selon ton lot.</i>")
        # Plus petite taille possible : 0.01 lot par position (deux positions en sortie partielle).
        n = 2 if s.get("exit", "partial") == "partial" else 1
        sl_usd = n * (s["per_001"].get("sl") or 0)
        if sl_usd and not s.get("risk_check"):   # remplacé par le bloc RISQUE quand il existe
            lines.append(f"⚠️ <b>Capital minimal conseillé : {_usd(sl_usd * 50)}</b> "
                         f"(au plus petit lot, {n} × 0.01, le SL coûte {_usd(sl_usd)} : "
                         f"il ne doit pas dépasser 2 % du compte)")

    lines += [
        "",
        "📊 <b>CONTEXTE</b>",
        f"• Confirmation : {escape(s['confirmation'])}",
        f"• Biais : {escape(s['bias'])} (score {s['score']:+d})",
        f"• Zone d'entrée : {px(s['zone'][0], d)} – {px(s['zone'][1], d)}",
        sep,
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
    "timeout": "⏹ Délai maximal du trade atteint : clôturé au prix du marché.",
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


PHOTO_CAPTION_LEN = 1024


def photo(png, caption=""):
    """Élément de message image pour send_texts."""
    return {"photo": png, "caption": caption}


def send_texts(texts):
    """Envoie des messages, dans l'ordre. Un élément est un texte (HTML) ou une
    image créée par `photo()`. Retourne None si Telegram n'est pas configuré,
    sinon True/False selon le succès de tous les envois."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram non configuré : aucun message envoyé.")
        return None

    ok = True
    for text in texts:
        try:
            if isinstance(text, dict):
                response = requests.post(
                    f"https://api.telegram.org/bot{token}/sendPhoto",
                    data={"chat_id": chat_id, "caption": text.get("caption", "")[:PHOTO_CAPTION_LEN],
                          "parse_mode": "HTML"},
                    files={"photo": ("analyse.png", text["photo"], "image/png")},
                    timeout=40,
                )
            else:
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
            print("[Telegram] " + ("Image envoyée." if isinstance(text, dict) else "Message envoyé."))
    return ok
