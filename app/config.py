"""Paramètres des marchés et des unités de temps analysés."""

# Marchés analysés. `symbols` et `names` servent à retrouver le bon instrument
# dans la liste `active_symbols` de Deriv (sans prendre « Gold Basket », etc.).
MARKETS = {
    "XAUUSD": {
        "label": "Or · XAU/USD",
        "emoji": "🟡",
        "symbols": ["frxXAUUSD", "XAUUSD"],
        "names": ["gold/usd", "goldusd"],
        "pip": 0.1,
    },
    "EURUSD": {
        "label": "EUR/USD",
        "emoji": "💶",
        "symbols": ["frxEURUSD", "EURUSD"],
        "names": ["eur/usd", "eurusd"],
        "pip": 0.0001,
    },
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
