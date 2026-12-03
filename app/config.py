"""Paramètres des marchés et des unités de temps analysés."""
import os

# Marchés analysés. `symbols` et `names` servent à retrouver le bon instrument
# dans la liste `active_symbols` de Deriv (sans prendre « Gold Basket », etc.).
MARKETS = {
    "XAUUSD": {
        "label": "Or · XAU/USD",
        "emoji": "🟡",
        "symbols": ["frxXAUUSD", "XAUUSD"],
        "names": ["gold/usd", "goldusd"],
        "pip": 0.1,
        "contract": 100,       # Deriv MT5 : 1 lot = 100 onces, 0.01 lot = 1 $ par mouvement de 1 $
    },
    "EURUSD": {
        "label": "EUR/USD",
        "emoji": "💶",
        "symbols": ["frxEURUSD", "EURUSD"],
        "names": ["eur/usd", "eurusd"],
        "pip": 0.0001,
        "contract": 100000,    # Deriv MT5 : 1 lot = 100 000 €, 0.01 lot = 0,10 $ par pip
    },
}

# Gestion du compte (Deriv MT5). Modifiable sans toucher au code avec les
# variables de dépôt GitHub CAPITAL_USD, RISK_PCT et TARGET_USD.
def _env_float(name, default):
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


MONEY = {
    "capital": _env_float("CAPITAL_USD", 20),   # capital du compte de trading, en $
    "risk_pct": _env_float("RISK_PCT", 5),      # perte maximale souhaitée par trade, en % du capital
    "target": _env_float("TARGET_USD", 7),      # gain visé par signal, en $
    "min_lot": 0.01,
    "lot_step": 0.01,
    "max_lot": 100.0,
}

# Unités de temps, de la plus haute à la plus basse : (secondes, bougies demandées).
TIMEFRAMES = {
    "D1": (86400, 400),
    "H4": (14400, 1000),
    "H1": (3600, 1000),
    "M15": (900, 1000),
    "M5": (300, 1000),
}

# Poids de chaque unité de temps dans le score global (total = 1).
TF_WEIGHTS = {"D1": 0.20, "H4": 0.30, "H1": 0.25, "M15": 0.15, "M5": 0.10}

# Poids de chaque composante dans le score d'une unité de temps (total = 1).
COMPONENT_WEIGHTS = {
    "ema_stack": 0.30,   # position du prix et ordre des EMA 20/50/200
    "ema_slope": 0.20,   # pente de l'EMA 50 rapportée à l'ATR
    "structure": 0.25,   # sommets/creux, BOS, CHoCH
    "macd": 0.15,        # histogramme MACD et son évolution
    "rsi": 0.10,         # momentum RSI autour de 50
}

# Seuil (en points de score, sur 100) au-delà duquel une unité de temps est directionnelle.
DIRECTION_THRESHOLD = 15

# Nombre de bougies H1 envoyées au graphique du dashboard.
CHART_CANDLES = 160

# Taille maximale de l'historique (une entrée par heure : 7 jours).
HISTORY_SIZE = 168

DISCLAIMER = (
    "Analyse technique automatique et indicative, non validée par backtest. "
    "Ce n'est pas un conseil en investissement ; aucun ordre n'est exécuté."
)
