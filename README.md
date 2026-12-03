# XAUUSD & EURUSD Analysis Bot — GitHub Actions (gratuit)

Ce projet exécute une analyse multi-timeframe de XAUUSD et EURUSD chaque heure avec GitHub Actions, envoie le rapport sur Telegram et alerte dès qu'un signal d'entrée se confirme (vérification toutes les 15 minutes). Il ne passe **aucun ordre** et ne demande aucun identifiant de compte Deriv.

## Important : confidentialité du dashboard
Pour avoir un dashboard GitHub Pages gratuit et accessible partout, le dépôt doit être **public** avec GitHub Free. Les fichiers `docs/data/latest.json` et `history.json` sont donc publics : n'y ajoute jamais d'information personnelle, de solde ou de données de compte. Les tokens Telegram restent dans GitHub Actions Secrets et ne sont pas publiés.
Si tu veux garder le dépôt privé, utilise Telegram uniquement ou accepte les limites de minutes GitHub Actions du dépôt privé ; le dashboard Pages gratuit peut ne pas être disponible.

## Installation sur GitHub
1. Crée un dépôt nommé `xauusd-analysis-bot`.
2. Pour le dashboard gratuit, choisis **Public**.
3. Téléverse tous les fichiers de ce projet à la racine du dépôt et pousse-les sur la branche `main`.
4. Dans le dépôt : **Settings → Secrets and variables → Actions → New repository secret**.
   - `TELEGRAM_BOT_TOKEN` : token obtenu auprès de `@BotFather`.
   - `TELEGRAM_CHAT_ID` : identifiant de ta conversation Telegram.
5. Dans **Settings → Pages**, choisis **GitHub Actions** comme source de déploiement.
6. Dans l'onglet **Actions**, active les workflows si GitHub le demande.
7. Ouvre **Actions → XAUUSD & EURUSD hourly analysis → Run workflow** pour lancer un premier test.

## Telegram
1. Dans Telegram, ouvre `@BotFather`, lance `/newbot` et copie le token.
2. Ouvre ton nouveau bot et envoie-lui `/start`.
3. Pour obtenir le chat ID, visite `https://api.telegram.org/bot<TON_TOKEN>/getUpdates` dans ton navigateur.
4. Repère `message.chat.id` dans la réponse.
5. Ajoute le token et le chat ID aux Secrets GitHub. Ne les mets jamais dans le code, dans un fichier `.env` publié, ni dans une capture d'écran.

## Planification
Le workflow s'exécute à la minute 17 de chaque heure UTC (20:17 à Madagascar), plutôt qu'à l'heure pile, car GitHub indique que les workflows programmés peuvent être retardés lors des périodes de forte charge. Tu peux aussi le lancer manuellement depuis l'onglet Actions.

GitHub Actions est gratuit sur les dépôts publics avec les runners standard. Sur les dépôts privés, les minutes sont soumises aux quotas du forfait. Consulte la documentation GitHub à jour.

## Données Deriv
Le projet utilise le WebSocket public Deriv, sans authentification, pour demander les symboles actifs et les bougies historiques. La sélection automatique Gold/XAU doit être vérifiée au premier lancement. Si besoin, ajoute une variable de dépôt `DERIV_SYMBOLS` (ex. `XAUUSD=frxXAUUSD,EURUSD=frxEURUSD`) pour imposer les symboles affichés dans le log `[Deriv] XAUUSD -> ...`.

Pour ajouter un autre marché, ajoute une entrée dans `MARKETS` (`app/config.py`).

Documentation officielle :
- https://developers.deriv.com/docs/data/active-symbols/
- https://developers.deriv.com/docs/data/ticks-history/

## Méthode d'analyse
Chaque marché est analysé sur 5 unités de temps (D1, H4, H1, M15, M5), uniquement sur des bougies clôturées.

**Score par unité de temps (−100 à +100)**, somme pondérée de :
- position du prix et ordre des EMA 20/50/200 (30 %) ;
- pente de l'EMA 50 rapportée à l'ATR (20 %) ;
- structure de marché : sommets/creux ascendants ou descendants, BOS, CHoCH (25 %) ;
- histogramme MACD et son évolution (15 %) ;
- momentum RSI autour de 50 (10 %).

**Score global** : moyenne pondérée D1 20 %, H4 30 %, H1 25 %, M15 15 %, M5 10 %.

| Score global | Biais |
|---|---|
| ≥ 50 et au moins 4 UT sur 5 alignées | fort |
| ≥ 30 | modéré |
| ≥ 15 | faible |
| < 15 | neutre / range |

Si D1 ou H4 va nettement dans le sens opposé (score ≥ 30), le biais perd un niveau : c'est un mouvement contre la tendance de fond. Un plan d'entrée indicatif n'est proposé qu'à partir d'un biais modéré. Il contient une zone (FVG non comblé ou EMA20 H1), une invalidation sous/sur le dernier pivot H1, et des objectifs sur les niveaux suivants avec leur ratio risque/rendement.

Les alertes signalent un RSI extrême, un prix étendu par rapport à l'EMA20, une absence de tendance (ADX < 20) et un marché fermé. Quand tous les marchés sont fermés (week-end), aucune notification n'est envoyée.

## Signaux d'entrée
Le workflow tourne toutes les 15 minutes. Un signal est envoyé sur Telegram quand, pour un marché au biais au moins modéré :
1. le prix revient dans la zone du plan (sur l'une des 4 dernières bougies M15) ;
2. une confirmation apparaît : bougie M15 clôturée dans le sens du biais, ou BOS/CHoCH en M5 ;
3. le prix n'a pas dépassé l'invalidation et le TP1 rapporte au moins 1,2 R.

Le message donne le sens (achat/vente), le prix d'entrée, l'heure d'exécution (heure de Madagascar) et une validité de 30 minutes, le SL (au moins 0,75 ATR H1) et deux objectifs avec leur ratio risque/rendement.

Le bot n'envoie qu'un signal à la fois par marché, puis attend 2 h après sa clôture. Il suit ensuite chaque signal sur les bougies M5 et envoie un message quand le TP1 est atteint (stop remonté à l'entrée), puis au TP2, au retour à l'entrée ou au SL. Si le SL et le TP1 sont touchés dans la même bougie M5, c'est le SL qui est retenu. Le résultat en R suppose 50 % de la position fermée au TP1. Les signaux et leur bilan sont dans `docs/data/signals.json` et sur le dashboard.

Le rapport complet reste envoyé une fois par heure, et à chaque lancement manuel.

### Taille de position (Deriv MT5)
Chaque signal donne le lot conseillé, le gain au TP et la perte au SL en dollars. Contrats utilisés : or 1 lot = 100 onces (0.01 lot = 1 $ par mouvement de 1 $), EUR/USD 1 lot = 100 000 € (0.01 lot = 0,10 $ par pip).

Le lot est le plus petit des deux : celui qui limite la perte au SL à `RISK_PCT` % du capital, et celui qui vise `TARGET_USD` au TP1. Il ne descend jamais sous 0.01. Si même 0.01 lot dépasse la perte maximale, le signal est marqué « trop risqué pour ton compte ». Sous 0.02 lot, impossible de fermer 50 % : le signal indique alors de fermer toute la position au TP.

Réglages par défaut, modifiables dans **Settings → Secrets and variables → Actions → Variables** :
| Variable | Défaut | Rôle |
|---|---|---|
| `CAPITAL_USD` | 20 | capital du compte de trading |
| `RISK_PCT` | 5 | perte maximale par trade, en % du capital |
| `TARGET_USD` | 7 | gain visé par signal |

## Limites
- Les signaux sont indicatifs : vérifie toujours le prix sur ta plateforme avant d'entrer et ne risque pas plus de 1 % du capital par trade.
- GitHub peut retarder les exécutions programmées de plusieurs minutes : un signal peut arriver avec un peu de retard.
- La pondération est un choix d'expert, pas un résultat de backtest : aucune performance n'est garantie.
- La détection de structure et de FVG reste algorithmique et simplifiée par rapport à une lecture ICT/SMC humaine.
- Les horaires GitHub Actions ne sont pas garantis à la minute exacte.
- Une analyse technique ne garantit aucun résultat financier.
