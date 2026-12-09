"""Images des analyses pour Telegram (PNG), dessinées avec matplotlib.

- report_chart(report) : une image par rapport horaire, un panneau H1 par
  marché (bougies, EMA 20/50/200, supports/résistances, FVG le plus proche,
  zone du plan d'entrée avec invalidation et objectifs).
- signal_chart(signal, m15) : bougies M15 récentes avec la zone, l'entrée, le
  SL, le TP1, le TP2 et le bandeau de risque (HORS BUDGET le cas échéant).

Les images ne changent rien à l'analyse : elles montrent ce que le bot a déjà
calculé. Heures affichées : Madagascar (UTC+3).
"""
import io
from datetime import datetime, timedelta, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

MG = timedelta(hours=3)
BG, PANEL, GRID, TEXT, MUTED = "#131722", "#1b2030", "#2a3045", "#e6e9ef", "#8b93a7"
BULL, BEAR = "#26a69a", "#ef5350"
EMA_COLORS = {"ema20": "#f6c343", "ema50": "#4f8cff", "ema200": "#c77dff"}
ARROW = {1: "▲", -1: "▼", 0: "▬"}


def _time_label(epoch, with_day=True):
    dt = datetime.fromtimestamp(int(epoch), timezone.utc) + MG
    return dt.strftime("%d/%m %Hh" if with_day else "%Hh%M")


def _style(ax):
    ax.set_facecolor(PANEL)
    for side in ax.spines.values():
        side.set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.grid(color=GRID, linewidth=0.5, alpha=0.6)
    ax.yaxis.tick_right()


def _draw_candles(ax, rows):
    """rows : [{time, open, high, low, close}] ; abscisse = rang (pas de trou le week-end)."""
    for i, c in enumerate(rows):
        color = BULL if c["close"] >= c["open"] else BEAR
        ax.vlines(i, c["low"], c["high"], color=color, linewidth=0.8)
        body = abs(c["close"] - c["open"]) or (c["high"] - c["low"]) * 0.02 or 1e-9
        ax.bar(i, body, bottom=min(c["open"], c["close"]), width=0.65, color=color, linewidth=0)
    n = len(rows)
    step = max(1, n // 7)
    ticks = list(range(0, n, step))
    ax.set_xticks(ticks)
    ax.set_xticklabels([_time_label(rows[i]["time"]) for i in ticks])
    ax.set_xlim(-1, n + n * 0.16)          # place à droite pour les étiquettes de niveaux


def _level(ax, y, color, label, decimals, style="--", width=1.0):
    """Ligne horizontale et son étiquette à droite, décalée si elle chevauche une autre."""
    ax.axhline(y, color=color, linestyle=style, linewidth=width, alpha=0.9)
    lo, hi = ax.get_ylim()
    gap = 0.03 * (hi - lo)
    placed = ax.__dict__.setdefault("_label_y", [])
    # Position libre la plus proche (au plus 2 crans) ; sinon, pas d'étiquette.
    ty = next((y + k * gap for k in (0, 1, -1, 2, -2) if all(abs(p - (y + k * gap)) >= gap for p in placed)),
              None)
    if ty is None:
        return
    placed.append(ty)
    x = ax.get_xlim()[1]
    ax.text(x, ty, f" {label} {y:.{decimals}f}", color=color, fontsize=7.5, va="center", ha="right",
            bbox={"facecolor": PANEL, "edgecolor": "none", "pad": 1, "alpha": 0.85})


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, facecolor=BG, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _ylim(ax, rows, extra=()):
    lo = min(c["low"] for c in rows)
    hi = max(c["high"] for c in rows)
    for v in extra:
        if v is not None:
            lo, hi = min(lo, v), max(hi, v)
    pad = (hi - lo) * 0.06 or 1e-6
    ax.set_ylim(lo - pad, hi + pad)
    return lo, hi


# --------------------------------------------------------------------------
# Rapport horaire
# --------------------------------------------------------------------------

def _market_panel(ax, m, last=120):
    chart = m.get("chart") or {}
    rows = chart.get("candles", [])[-last:]
    if not rows:
        ax.text(0.5, 0.5, f"{m.get('key', '')} : pas de données", color=MUTED, ha="center",
                transform=ax.transAxes)
        return
    d = m["decimals"]
    _style(ax)
    _draw_candles(ax, rows)
    index = {r["time"]: i for i, r in enumerate(rows)}
    for name, color in EMA_COLORS.items():
        pts = [(index[p["time"]], p["value"]) for p in chart.get(name, []) if p["time"] in index]
        if pts:
            ax.plot([p[0] for p in pts], [p[1] for p in pts], color=color, linewidth=1.1,
                    label=name.upper().replace("EMA", "EMA "))
    plan = m.get("plan") or {}
    extra = []
    if "zone" in plan:
        extra = [plan["zone"][0], plan["zone"][1], plan.get("stop"), plan.get("tp1")]
    lo, hi = _ylim(ax, rows, extra)
    span = hi - lo

    _level(ax, m["price"], TEXT, "Prix", d, "-", 0.7)
    if "zone" in plan:
        ax.axhspan(plan["zone"][0], plan["zone"][1], color="#ff9f1c", alpha=0.22, linewidth=0)
        ax.text(1, plan["zone"][1], f" Zone du plan : {plan['action']}", color="#ff9f1c", fontsize=8,
                va="bottom", fontweight="bold")
        _level(ax, plan["stop"], BEAR, "Invalidation", d, "-", 1.2)
        _level(ax, plan["tp1"], BULL, "TP1", d, "-", 1.2)
        if plan.get("tp2") and lo - 0.3 * span <= plan["tp2"] <= hi + 0.3 * span:
            _level(ax, plan["tp2"], BULL, "TP2", d, "--", 1.0)
            ax.set_ylim(min(ax.get_ylim()[0], plan["tp2"] - 0.03 * span),
                        max(ax.get_ylim()[1], plan["tp2"] + 0.03 * span))
    for lv in m["levels"]["resistances"]:
        if lv["price"] <= hi + 0.1 * span:
            _level(ax, lv["price"], BEAR, "R", d, ":", 0.9)
    for lv in m["levels"]["supports"]:
        if lv["price"] >= lo - 0.1 * span:
            _level(ax, lv["price"], BULL, "S", d, ":", 0.9)
    for kind, color in (("haussier", BULL), ("baissier", BEAR)):
        f = (m.get("fvg") or {}).get(kind)
        if f and lo - 0.1 * span <= f["bottom"] <= hi + 0.1 * span:
            start = next((i for i, r in enumerate(rows) if r["time"] >= f["epoch"]), 0)
            ax.fill_between([start, len(rows) - 1], f["bottom"], f["top"], color=color, alpha=0.18,
                            linewidth=0)
            ax.text(start, f["top"], f" FVG {f['tf']}", color=color, fontsize=7, va="bottom")

    tfs = " ".join(f"{tf}{ARROW[1 if t['score'] >= 15 else -1 if t['score'] <= -15 else 0]}"
                   for tf, t in m["timeframes"].items())
    closed = "" if m.get("market_open", True) else " · marché fermé"
    ax.set_title(f"{m['key']} · H1 · {m['price']:.{d}f}{closed}\n{m['bias']} (score {m['score']:+d}) · {tfs}",
                 color=TEXT, fontsize=10.5, loc="left")
    ax.legend(loc="upper left", fontsize=7, facecolor=PANEL, edgecolor=GRID, labelcolor=TEXT, ncol=3)


def report_chart(report):
    markets = [m for m in report["markets"].values() if "error" not in m and m.get("chart")]
    if not markets:
        return None
    fig, axes = plt.subplots(len(markets), 1, figsize=(10, 5.4 * len(markets)), facecolor=BG)
    axes = [axes] if len(markets) == 1 else list(axes)
    for ax, m in zip(axes, markets):
        _market_panel(ax, m)
    when = datetime.fromisoformat(report["created_at"]) + MG
    fig.text(0.01, 0.003, f"Analyse du {when:%d/%m/%Y %H:%M} (Madagascar) · indicative, pas un conseil "
                          "en investissement", color=MUTED, fontsize=7.5)
    fig.tight_layout(rect=(0, 0.012, 1, 1))
    return _png(fig)


# --------------------------------------------------------------------------
# Signal d'entrée
# --------------------------------------------------------------------------

def signal_chart(s, m15, last=96):
    """`m15` : DataFrame M15 (open, high, low, close, epoch) ; seules les bougies
    clôturées au moment du signal sont dessinées."""
    created = int(s["created_epoch"])
    df = m15[m15["epoch"] + 900 <= created + 60].tail(last)
    rows = [{"time": int(r.epoch), "open": float(r.open), "high": float(r.high),
             "low": float(r.low), "close": float(r.close)} for r in df.itertuples()]
    if not rows:
        return None
    d = s["decimals"]
    fig, ax = plt.subplots(figsize=(10, 5.6), facecolor=BG)
    _style(ax)
    _draw_candles(ax, rows)
    lo, hi = _ylim(ax, rows, [s["sl"], s["tp1"], s["tp2"], s["entry"]])
    ax.axhspan(s["zone"][0], s["zone"][1], color="#ff9f1c", alpha=0.2, linewidth=0)
    ax.text(1, s["zone"][1], " Zone d'entrée", color="#ff9f1c", fontsize=8, va="bottom")
    bull = s["direction"] > 0
    # Bandes risque (rouge) et objectif (vert) à droite des bougies.
    x0 = len(rows) - 0.5
    ax.fill_between([x0, x0 + len(rows) * 0.12], s["entry"], s["sl"], color=BEAR, alpha=0.18, linewidth=0)
    ax.fill_between([x0, x0 + len(rows) * 0.12], s["entry"], s["tp2"], color=BULL, alpha=0.14, linewidth=0)
    _level(ax, s["entry"], "#4f8cff", "Entrée", d, "-", 1.4)
    _level(ax, s["sl"], BEAR, "SL", d, "-", 1.4)
    _level(ax, s["tp1"], BULL, f"TP1 ({s['rr1']} R)", d, "-", 1.2)
    if s["tp2"] != s["tp1"]:
        _level(ax, s["tp2"], BULL, f"TP2 ({s['rr2']} R)", d, "--", 1.0)
    side = "ACHAT" if bull else "VENTE"
    ax.set_title(f"SIGNAL {side} · {s['market']} · M15 · entrée {s['entry']:.{d}f}\n"
                 f"{s.get('confirmation', '')}", color=BULL if bull else BEAR, fontsize=11, loc="left")
    r = s.get("risk_check")
    if r:
        if r["tradable"]:
            txt = (f"Compte {r['capital']:g} $ · lot {r['lot']:.2f} · perte si SL {r['risk_usd']:.2f} $ "
                   f"({r['risk_pct']:g} %)")
            color = BULL
        else:
            txt = (f"HORS BUDGET – NE PAS TRADER AVEC LE CAPITAL ACTUEL\n"
                   f"Au lot minimum : perte si SL {r['risk_at_min_lot_usd']:.2f} $ "
                   f"({r['risk_at_min_lot_pct']:g} % de {r['capital']:g} $) · "
                   f"capital nécessaire {r['capital_needed_2pct']:,.0f} $ (2 %)".replace(",", " "))
            color = BEAR
        fig.text(0.01, 0.045, txt, color="white", fontsize=9.5, fontweight="bold", va="bottom",
                 bbox={"facecolor": color, "edgecolor": "none", "pad": 5, "alpha": 0.95})
    when = datetime.fromtimestamp(created, timezone.utc) + MG
    fig.text(0.01, 0.003, f"Signal du {when:%d/%m/%Y %H:%M} (Madagascar) · aucun ordre exécuté, "
                          "pas un conseil en investissement", color=MUTED, fontsize=7.5)
    fig.tight_layout(rect=(0, 0.14 if r else 0.02, 1, 1))
    return _png(fig)
