"""Paramètres des marchés et des unités de temps analysés."""

def _fx(key, emoji, active=False):
    """Paire de devises Deriv MT5 : 1 lot = 100 000 unités de la devise de base."""
    base, quote = key[:3], key[3:]
    return {
        "label": f"{base}/{quote}", "emoji": emoji, "active": active,
        "symbols": [f"frx{key}", key], "names": [f"{base}/{quote}".lower(), key.lower()],
        "pip": 0.01 if quote == "JPY" else 0.0001, "contract": 100000,
        "base": base, "quote": quote,
    }


# Tous les marchés connus. `active` : analysé par le bot en direct. Les autres
# servent au backtest (python -m app.backtest --markets GBPUSD,...) avant d'être activés.
# `symbols` et `names` servent à retrouver l'instrument dans `active_symbols` de Deriv.
ALL_MARKETS = {
    "XAUUSD": {
        "label": "Or · XAU/USD", "emoji": "🟡", "active": True,
        "symbols": ["frxXAUUSD", "XAUUSD"], "names": ["gold/usd", "goldusd"],
        "pip": 0.1,
        "contract": 100,       # Deriv MT5 : 1 lot = 100 onces, 0.01 lot = 1 $ par mouvement de 1 $
        "base": "XAU", "quote": "USD",
    },
    "EURUSD": _fx("EURUSD", "💶", active=True),
    "GBPUSD": _fx("GBPUSD", "💷"),
    "USDJPY": _fx("USDJPY", "💴"),
    "GBPJPY": _fx("GBPJPY", "💷"),
    "EURJPY": _fx("EURJPY", "💶"),
    "AUDUSD": _fx("AUDUSD", "🦘"),
    "USDCAD": _fx("USDCAD", "🍁"),
    "USDCHF": _fx("USDCHF", "🇨🇭"),
}
MARKETS = {k: v for k, v in ALL_MARKETS.items() if v["active"]}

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

# Règles des signaux, choisies d'après le backtest du 04/12/2026 sur 180 jours
# (python -m app.backtest --compare). Bougie de rejet M15 + TP1 à 2 R :
# +30,5 R sur 107 trades, gagnante sur les deux moitiés de la période, contre
# +13,2 R pour les anciennes règles (perdantes sur la première moitié).
# Les filtres de session et d'ADX dégradaient le résultat : ils restent désactivés.
STRATEGY = {
    "min_strength": 2,        # biais minimal pour un plan : 1 faible, 2 modéré, 3 fort
    "confirmation": "strict_m15",  # "candle" : bougie M15 dans le sens du biais ou BOS M5
                              # "strict" : bougie de rejet/englobante M15 ou BOS M5
                              # "strict_m15" : bougie de rejet/englobante M15 uniquement
    "confirmation_strong": None,  # confirmation en tendance forte (biais fort) ; None = la même
    "zone_lookback": 4,       # bougies M15 récentes où le prix doit avoir touché la zone
    "min_rr": 1.5,            # rendement minimal vers le TP1 au moment du signal, en R
    "sl_atr_min": 0.75,       # distance minimale du SL, en ATR H1
    "tp1_rr_min": 2.0,        # le TP1 est le premier niveau au-delà de ce ratio
    "tp2_rr": 3.0,            # TP2, en R
    "sessions": None,         # heures UTC autorisées, ex. (7, 20) ; None = toute la journée
    "min_adx_h1": 0,          # ADX H1 minimal (0 = pas de filtre)
    "cooldown_min": 120,      # pause sur un marché après la clôture d'un signal
    "max_hours": 72,          # trade de tendance encore ouvert après ce délai : fermé au prix du marché
    # Retournement : CHoCH H1 confirmé par le M15, entrée sur le premier rebond M15
    # sans attendre que le H4 suive.
    "reversal_enabled": False,
    "reversal_min_m15": 50,   # score M15 minimal dans le sens du retournement
    "reversal_min_h1": 20,    # score H1 minimal dans le sens du retournement
    # Stratégie range (marché sans tendance) : vente en haut du range, achat en bas.
    # Désactivée : backtest 180 jours perdant sur la plupart des marchés
    # (or −10 R, EUR/USD −8,3 R) ; voir le README.
    "range_enabled": False,
    "range_max_adx_h1": 20,   # ADX H1 maximal pour considérer le marché en range
    "range_max_adx_h4": 25,
    "range_lookback_h1": 48,  # bornes du range : plus haut / plus bas des 48 dernières bougies H1
    "range_min_atr": 1.5,     # hauteur du range, en ATR H1
    "range_max_atr": 8.0,
    "range_band": 0.2,        # zones d'entrée : 20 % supérieurs / inférieurs du range
    "range_min_rr": 1.0,      # TP1 (milieu du range) à au moins 1 R
    # Limite de stop : testée à 2,5 ATR H1, elle fait chuter le résultat de +38 R à +10 R
    # sur 240 jours (les trades à stop large font partie des gagnants) : pas de limite.
    "max_sl_atr": None,       # ignorer un signal dont le stop dépasse ce multiple de l'ATR H1
    # Garde-fou des bots sérieux : après 2 stops dans la journée (UTC) sur un marché,
    # plus de signal ce jour-là. Sans effet mesurable au backtest (cas rare), gardé par sécurité.
    "max_losses_per_day": 2,
    # Setups supplémentaires, testés le 07/12/2026 (180 jours, or + EUR/USD, retard 10 min) :
    # règles actuelles 107 trades +27,2 R (1re moitié +2,6 R). Cassure H4 alignée :
    # 193 trades +43,9 R mais -6,1 R sur la 1re moitié et drawdown 16,6 R (lookback 48 :
    # +53 R, -3,5 R sur la 1re moitié). Scalping : ~0 R après spread, perdant sur EUR/USD.
    # Gain dépendant du régime de marché : désactivés. Chaque famille (swing, cassure,
    # scalp) a sa propre position ; jamais d'achat et de vente en même temps sur un marché.
    # Scalping M15/M5 : tendance M15 nette, repli vers l'EMA20 M15, rejet M5, trade court.
    "scalp_enabled": False,
    "scalp_markets": None,    # marchés où le scalping est actif (None = tous)
    "scalp_min_m15": 40,      # score M15 minimal dans le sens du trade
    "scalp_min_m5": 15,       # score M5 minimal dans le sens du trade
    "scalp_min_h1": 0,        # score H1 minimal (0 = H1 pas contre)
    "scalp_sl_atr_min": 1.0,  # distance minimale du SL, en ATR M15
    "scalp_tp1_rr": 1.5,
    "scalp_tp2_rr": 2.5,
    "scalp_min_rr": 1.2,
    "scalp_max_hours": 8,     # clôturé au prix du marché après ce délai
    # Stop/objectif fixes testés le 08/12/2026 sur l'or (4/4, 5/3, 3/5, 10/5 $) : aucune version
    # gagnante sur les deux moitiés, toutes ruinent un compte de 10 $. Voir le README.
    "scalp_fixed_sl": None,   # stop fixe en unités de prix (ex. 4 = 4 $ sur l'or pour 0.01 lot) ; None = en ATR
    "scalp_fixed_tp": None,   # objectif fixe en unités de prix, utilisé avec scalp_fixed_sl
    # Cassure : clôture H1 au-delà du plus haut / plus bas des 24 bougies H1 précédentes.
    "breakout_enabled": False,
    "breakout_lookback": 24,
    "breakout_min_body": 0.5, # corps de la bougie de cassure, en part de sa hauteur
    "breakout_min_h4": 15,    # score H4 minimal dans le sens de la cassure (15 : meilleur au test)
    "breakout_max_ext": 1.0,  # clôture au plus à 1 ATR H1 du niveau cassé
    "breakout_tp1_rr": 2.0,
    "breakout_tp2_rr": 3.0,
    "breakout_min_rr": 1.5,
    "require_h4": False,      # exiger un H4 orienté dans le sens du trade (score >= 15)
    "exit": "partial",        # "partial" : 50 % au TP1 puis stop à l'entrée, reste au TP2
                              # "tp1" : tout fermer au TP1 ; "tp2" : stop à l'entrée au TP1, tout au TP2
}

# Nombre de bougies H1 envoyées au graphique du dashboard.
CHART_CANDLES = 160

# Taille maximale de l'historique (une entrée par heure : 7 jours).
HISTORY_SIZE = 168

DISCLAIMER = (
    "Analyse technique automatique et indicative. Un backtest positif ne garantit pas l'avenir. "
    "Ce n'est pas un conseil en investissement ; aucun ordre n'est exécuté."
)
