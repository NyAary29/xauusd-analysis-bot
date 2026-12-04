# XAUUSD & EURUSD Analysis Bot — GitHub Actions (gratuit)

Ce projet analyse XAUUSD et EURUSD sur plusieurs unités de temps toutes les 15 minutes avec GitHub Actions. Il envoie un rapport complet sur Telegram environ une fois par heure, et alerte dès qu'un signal d'entrée se confirme. Il ne passe **aucun ordre** et ne demande aucun identifiant de compte Deriv.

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

## Planification et messages Telegram
Le workflow **XAUUSD & EURUSD hourly analysis** est lancé toutes les 15 minutes par **cron-job.org**, aux minutes 01, 16, 31 et 46. C'est juste après la clôture de chaque bougie M15, le moment où une bougie de confirmation peut apparaître. Madagascar (UTC+3) n'a qu'un décalage d'heures entières, donc les minutes sont les mêmes à l'heure locale.

La planification interne de GitHub (minutes 07, 22, 37, 52) reste active en secours. Elle n'est pas fiable : lors des premiers jours du projet, GitHub n'a lancé qu'un seul passage programmé en 20 heures. Si les deux lancent le bot à quelques minutes d'écart, le second passage ne renvoie ni le rapport ni le même signal.

À chaque passage, le bot n'envoie un message que s'il a quelque chose à dire :

| Message | Quand |
|---|---|
| 📊 Rapport d'analyse complet | environ une fois par heure (au premier passage au moins 55 minutes après le précédent), et à chaque lancement manuel |
| 🚨 Signal d'entrée | dès qu'un signal se confirme, à n'importe quel passage |
| 🎯 Suivi d'un trade (TP1, TP2, retour à l'entrée, SL) | au passage qui suit le moment où le niveau est touché |

Aucun rapport n'est envoyé quand les deux marchés sont fermés, c'est-à-dire le week-end. Pour recevoir un rapport tout de suite : **Actions → XAUUSD & EURUSD hourly analysis → Run workflow**.

Sans le déclencheur externe, les horaires ne sont pas garantis : GitHub lance souvent les workflows programmés avec 5 à 30 minutes de retard, et en saute parfois.

### Configurer le déclencheur externe (cron-job.org)
**1. Créer un token GitHub limité à ce dépôt**
- GitHub → photo de profil → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
- Nom : `cron-job xauusd` ; Expiration : 1 an (note la date pour le renouveler).
- **Repository access → Only select repositories →** `xauusd-analysis-bot`.
- **Permissions → Repository permissions → Actions : Read and write**. Ne coche rien d'autre.
- Génère le token et copie-le (il commence par `github_pat_`). Il ne pourra plus être affiché ensuite.

**2. Créer la tâche sur cron-job.org**
- Crée un compte gratuit sur https://cron-job.org, puis **Create cronjob**.
- Title : `xauusd bot` ; URL :
  `https://api.github.com/repos/NyAary29/xauusd-analysis-bot/actions/workflows/hourly-analysis.yml/dispatches`
- Execution schedule → **Custom** : minutes `1,16,31,46`, toutes les heures, tous les jours.
- Onglet **Advanced** :
  - Request method : **POST** ;
  - Headers :
    - `Authorization` : `Bearer github_pat_…` (ton token) ;
    - `Accept` : `application/vnd.github+json` ;
    - `X-GitHub-Api-Version` : `2022-11-28` ;
    - `Content-Type` : `application/json` ;
  - Request body : `{"ref":"main","inputs":{"force_report":"false"}}`
- Enregistre, puis clique sur **Test run** : la réponse attendue est **204 No Content**, et un nouveau passage apparaît dans l'onglet Actions.

En cas de réponse 401 ou 403, le token est faux, expiré ou n'a pas le droit Actions. En cas de 404, vérifie l'URL et que le token donne bien accès à ce dépôt. En cas de 422, vérifie le corps de la requête.

Le token ne donne accès qu'à ce dépôt et ne peut que lancer des workflows. Pour le révoquer, supprime-le dans GitHub (Fine-grained tokens).

Le workflow **Weekly backtest** tourne le samedi à 06:30 UTC (09:30 à Madagascar) et met à jour la section Backtest du dashboard.

GitHub Actions est gratuit sur les dépôts publics avec les runners standard. Sur les dépôts privés, les minutes sont soumises aux quotas du forfait. Consulte la documentation GitHub à jour.

## CI/CD
Le workflow **CI/CD** (`.github/workflows/ci-cd.yml`) se lance à chaque push sur `main` :
1. **Tests** : compilation du code Python, tests unitaires (`tests/`), validité des fichiers JSON du dashboard, syntaxe JavaScript du dashboard ;
2. **Déploiement** : si les tests passent, le dashboard GitHub Pages est republié immédiatement, sans attendre le prochain passage du bot.

Le code du bot n'a pas besoin d'être déployé : chaque passage programmé utilise automatiquement la dernière version de `main`. Attention : un push qui casse les tests est quand même utilisé au passage suivant. Regarde l'onglet Actions après chaque push, ou passe par une pull request (les tests tournent aussi sur les pull requests, sans déploiement).

Les commits de données que le bot pousse toutes les 15 minutes ne relancent pas ce workflow. Ils empêchent par contre un `git push` direct si tu n'as pas leurs commits en local. Dans ce cas :

```bash
git pull --rebase origin main
git push origin main
```

Lancer les tests en local :

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest -q tests
```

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
2. la dernière bougie M15 confirme la réaction : **bougie de rejet** (longue mèche dans la zone, clôture dans le sens du biais) ou **bougie englobante** ;
3. le prix n'a pas dépassé l'invalidation et le TP1 rapporte au moins 1,5 R (le TP1 est le premier niveau situé à 2 R ou plus) ;
4. aucune annonce économique majeure n'est prévue à ± 30 minutes.

Ces règles ont été choisies avec le backtest (180 jours, avril à décembre 2026) :

| Version | Trades | Réussite | Total | Moyenne par trade | 1re moitié | 2e moitié |
|---|---|---|---|---|---|---|
| Anciennes règles (bougie M15 dans le sens du biais ou BOS M5, TP1 ≥ 1,5 R) | 119 | 48 % | +13,2 R | +0,11 R | −3,4 R | +16,6 R |
| **Actuelles (bougie de rejet ou englobante M15, TP1 ≥ 2 R)** | 107 | 51 % | **+30,5 R** | +0,29 R | +3,1 R | +27,5 R |

Un filtre de sessions (7 h – 20 h UTC) ou d'ADX dégradait le résultat : ils ne sont pas activés. La pire baisse mesurée est d'environ 9 R : avec 1 $ de risque par trade sur un compte de 20 $, c'est près de la moitié du capital. Il faut s'y attendre.

Le message donne le sens (achat/vente), le prix d'entrée, l'heure d'exécution (heure de Madagascar) et une validité de 30 minutes, le SL (au moins 0,75 ATR H1) et deux objectifs avec leur ratio risque/rendement.

Le bot n'envoie qu'un signal à la fois par marché, puis attend 2 h après sa clôture. Il suit ensuite chaque signal sur les bougies M5 et envoie un message quand le TP1 est atteint (stop remonté à l'entrée), puis au TP2, au retour à l'entrée ou au SL. Si le SL et le TP1 sont touchés dans la même bougie M5, c'est le SL qui est retenu. Le résultat en R suppose 50 % de la position fermée au TP1. Les signaux et leur bilan sont dans `docs/data/signals.json` et sur le dashboard.

Le rapport complet reste envoyé une fois par heure, et à chaque lancement manuel.

### Taille de position et compte réel / démo (Deriv MT5)
Chaque signal donne le lot conseillé, le gain au TP et la perte au SL en dollars. Contrats utilisés : or 1 lot = 100 onces (0.01 lot = 1 $ par mouvement de 1 $), EUR/USD 1 lot = 100 000 € (0.01 lot = 0,10 $ par pip).

Le lot est le plus grand qui garde la perte au SL sous `RISK_PCT` % du capital, sans descendre sous 0.01. Les objectifs sont exprimés en R (1 R = la perte au stop), pas en dollars fixes.

Si même 0.01 lot fait perdre plus que cette limite (cas de l'or avec un petit capital : un stop de 17 $ coûte 17 $ au lot minimum), le signal est marqué **🧪 DÉMO** : il est à suivre sur un compte démo Deriv, et le message indique le capital qu'il faudrait pour le prendre en réel. Les signaux que ton compte peut prendre sont marqués **💵 RÉEL**. Le dashboard affiche le bilan des deux séparément. Sous 0.02 lot, impossible de fermer 50 % : le signal indique alors de fermer toute la position au TP.

Réglages, modifiables dans **Settings → Secrets and variables → Actions → Variables** :
| Variable | Défaut | Rôle |
|---|---|---|
| `CAPITAL_USD` | 20 | capital du compte de trading réel |
| `RISK_PCT` | 5 | perte maximale par trade, en % du capital |

La variable `TARGET_USD` n'est plus utilisée et peut être supprimée.

### Retard des notifications
GitHub Actions lance souvent les tâches programmées avec 5 à 30 minutes de retard. Chaque signal indique donc un **prix à ne pas dépasser** : au-delà, le TP1 ne rapporte plus assez par rapport au risque, et il vaut mieux laisser passer le trade.

### Annonces économiques
Le bot lit le calendrier public de ForexFactory. Aucun nouveau signal n'est émis entre 30 minutes avant et 30 minutes après une annonce à fort impact : USD pour l'or, USD et EUR pour l'EUR/USD (NFP, CPI, FOMC, BCE…). Le rapport horaire liste les annonces des 12 prochaines heures. Si le calendrier est indisponible, le bot continue sans ce filtre.

## Backtest
`python -m app.backtest` rejoue le bot sur l'historique Deriv avec exactement le même code que le bot en direct. Une analyse est faite toutes les 15 minutes, uniquement sur les bougies déjà clôturées. L'entrée est simulée 10 minutes après le signal, au prix de ce moment, avec un spread estimé (0,35 $ sur l'or, 1,2 pip sur l'EUR/USD). Si le prix a dépassé le seuil indiqué dans le message, le trade est ignoré.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.backtest --days 180             # règles actuelles
.venv/bin/python -m app.backtest --days 180 --compare   # compare plusieurs versions des règles
.venv/bin/python -m app.backtest --days 180 --save      # publie le résultat sur le dashboard
```

Les règles des signaux sont regroupées dans `STRATEGY` (`app/config.py`) et les versions comparées dans `VARIANTS` (`app/backtest.py`). Le workflow **Weekly backtest** relance le backtest chaque samedi et met à jour la section Backtest du dashboard.

Limites du backtest : Deriv ne fournit qu'un an d'historique en D1, donc l'EMA200 D1 est calculée sur moins de bougies au début de la période ; le spread réel varie (il s'élargit pendant les annonces) ; quelques mois de données donnent une estimation, pas une garantie.

## Limites
- Les signaux sont indicatifs : vérifie toujours le prix sur ta plateforme avant d'entrer.
- GitHub peut retarder les exécutions programmées de plusieurs minutes, ou en sauter certaines.
- Un backtest positif sur quelques mois ne garantit pas les résultats futurs.
- La détection de structure et de FVG reste algorithmique et simplifiée par rapport à une lecture ICT/SMC humaine.
- Une analyse technique ne garantit aucun résultat financier.
