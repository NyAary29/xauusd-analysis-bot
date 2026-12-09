"""Taille de position et risque réel en USD, pour un compte de petite taille.

Le bot n'exécute aucun ordre. Ce module dit, pour un setup donné, combien de
lots prendre pour rester dans le risque visé, et si c'est seulement possible :
le lot minimum Deriv (0.01) impose un risque plancher que le compte de
référence ne peut pas toujours supporter. Le stop n'est jamais rapproché pour
faire entrer un trade dans le budget : le setup est alors marqué HORS BUDGET.

Risque d'une position = lots x taille du contrat x (distance entrée–stop + spread
+ glissement), converti en USD, plus la commission éventuelle.
"""
import math

from .config import ACCOUNT, ALL_MARKETS, COMMISSION_PER_LOT, SLIPPAGE, SPREAD

OUT_OF_BUDGET = "HORS BUDGET – NE PAS TRADER AVEC LE CAPITAL ACTUEL"


def usd_per_price_unit(key, price, usd_rates=None):
    """Valeur en USD d'un mouvement de 1 (unité de prix) pour 1 lot."""
    cfg = ALL_MARKETS[key]
    quote = cfg.get("quote", "USD")
    if quote == "USD":
        return cfg["contract"]
    if cfg.get("base") == "USD":
        return cfg["contract"] / price
    rate = (usd_rates or {}).get(quote)
    if not rate:
        raise ValueError(f"Cours USD/{quote} nécessaire pour convertir le risque de {key}")
    return cfg["contract"] / rate


def min_position(key, exit_mode):
    """Plus petite position possible : la sortie partielle demande deux lots minimum."""
    lot = ALL_MARKETS[key].get("min_lot", 0.01)
    return lot * (2 if exit_mode == "partial" else 1)


def position(key, entry, sl, tp1=None, tp2=None, exit_mode="tp2", account=None, usd_rates=None,
             spread=None, slippage=None):
    """Calcul complet de la position pour le compte de référence.

    Retour : dict avec le lot conseillé (0 si impossible), le risque au lot
    minimum en USD et en % du capital, le capital nécessaire pour 1 % et 2 %,
    et `tradable` (risque au lot minimum <= max_risk_pct du capital)."""
    acc = {**ACCOUNT, **(account or {})}
    cfg = ALL_MARKETS[key]
    step = cfg.get("lot_step", 0.01)
    spread = SPREAD.get(key, 0.0) if spread is None else spread
    slippage = SLIPPAGE.get(key, 0.0) if slippage is None else slippage
    value = usd_per_price_unit(key, entry, usd_rates)
    dist = abs(entry - sl)
    cost_dist = dist + spread + slippage
    risk_per_lot = value * cost_dist + COMMISSION_PER_LOT

    min_lots = min_position(key, exit_mode)
    risk_min = min_lots * risk_per_lot
    capital = acc["capital"]
    budget = capital * acc["risk_pct"] / 100
    budget_max = capital * acc["max_risk_pct"] / 100
    # Lot le plus grand au pas Deriv qui reste dans le risque visé (arrondi vers le bas).
    lot = math.floor(budget / risk_per_lot / step + 1e-9) * step if risk_per_lot > 0 else 0.0
    if exit_mode == "partial":
        lot = math.floor(lot / (2 * step) + 1e-9) * 2 * step
    lot = round(lot, 2)
    tradable = risk_min <= budget_max + 1e-9
    if lot < min_lots:
        lot = min_lots if tradable else 0.0
    risk_lot = lot * risk_per_lot

    def gain(tp):
        if tp is None:
            return None
        return round(min_lots * value * max(abs(tp - entry) - spread - slippage, 0), 2)

    return {
        "lot": lot,
        "risk_usd": round(risk_lot, 2),
        "risk_pct": round(100 * risk_lot / capital, 1) if capital else None,
        "min_lot": min_lots,
        "risk_at_min_lot_usd": round(risk_min, 2),
        "risk_at_min_lot_pct": round(100 * risk_min / capital, 1) if capital else None,
        "gain_tp1_at_min_lot_usd": gain(tp1),
        "gain_tp2_at_min_lot_usd": gain(tp2),
        "budget_usd": round(budget_max, 2),
        "capital": capital,
        "capital_needed_1pct": round(risk_min / 0.01, 0),
        "capital_needed_2pct": round(risk_min / 0.02, 0),
        "spread": spread,
        "tradable": tradable,
        "label": "TRADABLE" if tradable else OUT_OF_BUDGET,
    }


class DailyGuard:
    """Garde-fous du compte : une position à la fois, perte du jour plafonnée,
    deux pertes par jour au plus. Pas de martingale : le lot ne dépend jamais
    des résultats précédents."""

    def __init__(self, account=None):
        self.acc = {**ACCOUNT, **(account or {})}

    def allows(self, trades_today, open_positions):
        """trades_today : résultats en USD des trades clôturés du jour (UTC)."""
        if open_positions >= self.acc["max_open_positions"]:
            return False, "Une position est déjà ouverte"
        losses = sum(1 for r in trades_today if r < 0)
        if losses >= self.acc["max_losses_per_day"]:
            return False, f"{losses} pertes aujourd'hui : plus de trade avant demain"
        loss = -sum(trades_today)
        if loss >= self.acc["capital"] * self.acc["max_daily_loss_pct"] / 100 - 1e-9:
            return False, "Perte maximale du jour atteinte"
        return True, None
