"""Paramètres des marchés et des unités de temps analysés."""

def _fx(key, emoji, active=False):
    """Paire de devises Deriv MT5 : 1 lot = 100 000 unités de la devise de base."""
    base, quote = key[:3], key[3:]
    return {
        "label": f"{base}/{quote}", "emoji": emoji, "active": active,
        "symbols": [f"frx{key}", key], "names": [f"{base}/{quote}".lower(), key.lower()],
        "pip": 0.01 if quote == "JPY" else 0.0001, "contract": 100000,
        "base": base, "quote": quote, "min_lot": 0.01, "lot_step": 0.01,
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
        "base": "XAU", "quote": "USD", "min_lot": 0.01, "lot_step": 0.01,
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
    # RSI : le RSI 14 ressort d'une zone extrême (repasse au-dessus de rsi_low : achat ;
    # sous 100 - rsi_low : vente) à la clôture d'une bougie de l'UT rsi_tf.
    # Même famille que la tendance : une seule position à la fois par marché.
    # Désactivé : meilleure version (H1, 40/60, H4 aligné) +22,4 R sur or + EUR/USD en 240 jours,
    # mais -3,4 R sur 5 paires jamais vues, et aucun gain ajouté pour un compte de 200 $ (README).
    "rsi_enabled": False,
    "rsi_tf": "H1",           # "H1" ou "M15"
    "rsi_low": 30,            # 30 = niveaux 30/70 ; 40 = niveaux 40/60 (repli dans une tendance)
    "rsi_min_h4": None,       # score H4 minimal dans le sens du trade ; None = H4 libre
    "rsi_tp1_rr": 2.0,
    "rsi_tp2_rr": 3.0,
    "rsi_min_rr": 1.5,
    "require_h4": False,      # exiger un H4 orienté dans le sens du trade (score >= 15)
    "exit": "tp2",            # "tp2" : stop à l'entrée au TP1, tout au TP2 (une position de 0.01 lot suffit)
                              # "partial" : 50 % au TP1 puis stop à l'entrée, reste au TP2 (2 x 0.01 lot minimum)
                              # "tp1" : tout fermer au TP1
}

# --------------------------------------------------------------------------
# Assistant ICT / SMC (app/smc.py, app/smc_strategies.py, app/risk.py)
# --------------------------------------------------------------------------

# Compte de référence. Le bot n'exécute aucun ordre : ces valeurs servent à
# calculer le lot et le risque réel affichés avec chaque setup.
ACCOUNT = {
    "capital": 200.0,         # USD (20 $ jusqu'au 11/12/2026)
    "currency": "USD",
    "risk_pct": 1.0,          # risque visé par trade (le lot est calculé pour ce risque)
    "max_risk_pct": 2.0,      # au-delà, setup « HORS BUDGET » (affiché pour observation seulement)
    "max_daily_loss_pct": 3.0,
    "max_losses_per_day": 2,
    "max_open_positions": 1,
}

# Coûts d'exécution estimés sur Deriv MT5 (prudents), en unités de prix.
# Pas de commission sur les comptes Deriv MT5 standard : le coût est dans le spread.
SPREAD = {"XAUUSD": 0.35, "EURUSD": 0.00012, "GBPUSD": 0.00016, "USDJPY": 0.016,
          "GBPJPY": 0.03, "EURJPY": 0.022, "AUDUSD": 0.00015, "USDCAD": 0.0002, "USDCHF": 0.00018}
SLIPPAGE = {"XAUUSD": 0.10, "EURUSD": 0.00002}
COMMISSION_PER_LOT = 0.0

# Paramètres des trois moteurs. Fenêtres en nombre de bougies.
SMC = {
    "swing_left": 2, "swing_right": 2,       # pivots M15/M5
    "htf_swing": 3,                           # pivots H1/H4/D1 (3 bougies de part et d'autre)
    "disp_atr": 1.0,                          # displacement : corps >= 1 ATR
    "fvg_min_gap_atr": 0.1,
    "eq_tol_atr": 0.1,                        # equal highs/lows : écart <= 0.1 ATR
    "poi_max_age": 96,                        # zone M15 (OB/FVG) prise en compte : 24 h
    "retest_bars": 3,                         # le retour en zone doit dater des 3 dernières M15
    "m5_bars": 3,                             # confirmation sur les 3 dernières M5 clôturées
    "sweep_max_age": 16,                      # reversal : sweep dans les 4 dernières heures
    "choch_max_after_sweep": 12,              # CHoCH au plus 3 h après le sweep
    "breakout_max_age": 16,                   # breakout : cassure dans les 4 dernières heures
    "breakout_min_body_atr": 0.8,
    "retest_tol_atr": 0.25,
    "sl_buffer_atr": 0.1,                     # marge sous l'invalidation, en ATR M15
    "min_sl_atr_m15": 0.5,                    # stop plus serré que ça : bruit, setup rejeté
    "min_sl_spreads": 3,                      # stop d'au moins 3 spreads
    "max_sl_atr_h1": 2.0,                     # stop plus large : setup rejeté
    "max_chase_atr_m15": 0.5,                 # prix déjà parti à plus de 0.5 ATR de la zone : rejeté
    "min_rr": 1.5,                            # TP1 à au moins 1.5 R
    "max_tp1_rr": 4.0,                        # au-delà, TP1 = tp1_default_rr
    "tp1_default_rr": 2.0,
    "tp2_rr": 3.0,
    "min_room_r": 1.0,                        # liquidité H1 opposée à moins de 1 R : rejeté
    "require_discount": True,                 # trend : achat en discount, vente en premium (H1)
    "exit": "tp2",                            # "tp2" : stop à l'entrée au TP1, tout au TP2 (1 seul lot de 0.01 suffit)
                                              # "partial" : 50 % au TP1 (2 x 0.01 lot minimum) ; "tp1" : tout au TP1
    "max_hours": 24,                          # trade intraday encore ouvert : clôturé au marché
    # Score minimal par session (le score ne remplace jamais les conditions obligatoires).
    "min_score": {"overlap": 60, "london": 60, "newyork": 60, "asia": 75, "off": 80},
    "engines": {"trend": True, "reversal": True, "breakout": True},
}

# Nombre de bougies H1 envoyées au graphique du dashboard.
CHART_CANDLES = 160

# Taille maximale de l'historique (une entrée par heure : 7 jours).
HISTORY_SIZE = 168

DISCLAIMER = (
    "Analyse technique automatique et indicative. Un backtest positif ne garantit pas l'avenir. "
    "Ce n'est pas un conseil en investissement ; aucun ordre n'est exécuté."
)
