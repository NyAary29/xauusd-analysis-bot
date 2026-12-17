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
| 📊 Rapport d'analyse complet, suivi d'une image H1 | environ une fois par heure (au premier passage au moins 55 minutes après le précédent), et à chaque lancement manuel |
| 🚨 Signal d'entrée, suivi d'une image M15 | dès qu'un signal se confirme, à n'importe quel passage |
| 🎯 Suivi d'un trade (TP1, TP2, retour à l'entrée, SL) | au passage qui suit le moment où le niveau est touché |

### Images (`app/charts.py`)
Les images montrent ce que le bot a déjà calculé, sans rien changer à l'analyse. Elles sont dessinées avec matplotlib, sur fond sombre, heures de Madagascar :
- **Rapport horaire** : un panneau H1 par marché (environ 5 derniers jours). On y voit les bougies, les EMA 20/50/200, les supports (S) et résistances (R), le FVG le plus proche, et la zone du plan d'entrée avec son invalidation et ses objectifs. Le titre donne le biais et la direction par unité de temps.
- **Signal d'entrée** : bougies M15 clôturées au moment du signal (24 dernières heures), avec la zone d'entrée, l'entrée, le SL, le TP1 et le TP2. Un bandeau indique le risque pour le compte de référence (200 $), ou « HORS BUDGET – NE PAS TRADER AVEC LE CAPITAL ACTUEL ».

Si une image ne peut pas être générée, le message texte part quand même (avertissement `::warning::` dans GitHub Actions). Le test discret ICT / SMC n'envoie aucune image.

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

### Quand une exécution est rouge
- **Deriv en panne** : le bot réessaie pendant quelques minutes, puis saute le passage. L'exécution reste verte, avec un avertissement jaune « Deriv est en panne, passage sauté » ; aucune donnée n'est publiée, aucun message n'est envoyé, et le suivi des signaux ouverts est rattrapé au passage suivant. Elle ne devient rouge que si aucune analyse n'a réussi depuis plus de 2 h (`OUTAGE_TOLERANCE` dans `app/run_once.py`) ou si l'erreur ne vient pas de Deriv.
- **Déploiement du dashboard** : GitHub met parfois quelques secondes à rendre visible le fichier à publier (« No artifacts named github-pages »). Le CI/CD attend alors 30 s et réessaie une fois. Le nom du fichier change à chaque tentative, donc **Re-run jobs** fonctionne.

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

Un filtre de sessions (7 h – 20 h UTC) ou d'ADX dégradait le résultat : ils ne sont pas activés. La pire baisse mesurée est d'environ 9 R, avec 5 pertes d'affilée : il faut s'y attendre. Avec 1 % de risque par trade, c'est environ 9 % du capital.

Le message donne le sens (achat/vente), le prix d'entrée, l'heure d'exécution (heure de Madagascar) et une validité de 30 minutes, le SL (au moins 0,75 ATR H1) et deux objectifs avec leur ratio risque/rendement.

Le bot n'envoie qu'un signal à la fois par marché, puis attend 2 h après sa clôture. Il suit ensuite chaque signal sur les bougies M5 et envoie un message quand le TP1 est atteint (stop remonté à l'entrée), puis au TP2, au retour à l'entrée ou au SL. Si le SL et le TP1 sont touchés dans la même bougie M5, c'est le SL qui est retenu. Le résultat en R suppose 50 % de la position fermée au TP1. Les signaux et leur bilan sont dans `docs/data/signals.json` et sur le dashboard.

Le rapport complet reste envoyé une fois par heure, et à chaque lancement manuel.

### Niveaux et taille de position
Le bot ne gère pas ton capital : il donne les niveaux (entrée, SL, TP1, TP2), leur distance en pips et en R, et ce que vaut le trade **pour 0.01 lot** sur Deriv MT5. Tu choisis ton lot toi-même. Contrats utilisés : or 1 lot = 100 onces (0.01 lot = 1 $ par mouvement de 1 $), EUR/USD 1 lot = 100 000 € (0.01 lot = 0,10 $ par pip).

Exemple : SL à 13 pips sur l'EUR/USD → 0.01 lot perd 1,30 $ ; 0.05 lot perd 6,50 $.

### Capital nécessaire
Depuis le 15/12/2026, chaque signal se prend avec **une seule position** : au TP1 tu montes le stop au prix d'entrée, puis toute la position vise le TP2. Le plus petit trade est donc 0.01 lot. Avant, la sortie partielle (50 % au TP1) demandait 2 × 0.01 lot, donc le double de risque. En contrepartie, un trade qui touche le TP1 puis revient à l'entrée finit à 0.

Le risque ne peut pas descendre sous la valeur du stop pour 0.01 lot. Au backtest (180 jours) :

| Marché | Stop pour 0.01 lot : médiane | Stop pour 0.01 lot : maximum | Capital pour risquer 2 % au plus |
|---|---|---|---|
| Or | environ 50 $ | environ 175 $ | environ 2 500 $ (médiane), 8 750 $ (maximum) |
| EUR/USD | environ 3,80 $ | environ 12 $ | environ 190 $ (médiane), 600 $ (maximum) |

**Avec un petit compte (moins de 2 500 $), ne prends pas les signaux sur l'or** : un seul stop peut coûter une grosse part du compte, ou tout le compte. Chaque signal indique le capital minimal conseillé pour ce trade : en dessous, laisse passer le trade.

### Risque réel dans chaque signal (compte de référence de 200 $)
Chaque signal commence par un bloc **RISQUE RÉEL**, calculé par `app/risk.py` pour le compte de `ACCOUNT` (`app/config.py`, 200 $ depuis le 11/12/2026, 20 $ avant) :
- distance du SL, plus le spread estimé ;
- lot à utiliser (risque visé 1 %, au pas de 0.01) et perte en $ et en % si le SL est touché ;
- capital nécessaire pour ne risquer que 2 % ou 1 % au plus petit lot.

Le risque compte le spread et le glissement estimés (`SPREAD`, `SLIPPAGE`). Le plus petit trade est 0.01 lot. Si ce plus petit trade risque plus de 2 % du capital (4 $ pour 200 $), le signal porte en tête **« HORS BUDGET – NE PAS TRADER AVEC LE CAPITAL ACTUEL »** : il reste affiché pour l'observation et l'apprentissage. Ce calcul ne change ni la détection ni les niveaux des signaux. Le stop n'est jamais rapproché pour entrer dans le budget.

Exemple réel : le signal or du 04/12/2026 (SL à 144,86 $) aurait coûté 145,31 $ à 0.01 lot, soit 73 % d'un compte de 200 $. Il faudrait environ 7 300 $ pour ne risquer que 2 %.

Les résultats sont suivis en R (1 R = la distance au stop) et en pips. Le bilan du dashboard est donc le même quel que soit le lot de chacun.

Les variables de dépôt `CAPITAL_USD`, `RISK_PCT` et `TARGET_USD` ne sont plus utilisées et peuvent être supprimées.

### Retard des notifications
GitHub Actions lance souvent les tâches programmées avec 5 à 30 minutes de retard. Chaque signal indique donc un **prix à ne pas dépasser** : au-delà, le TP1 ne rapporte plus assez par rapport au risque, et il vaut mieux laisser passer le trade.

### Annonces économiques
Le bot lit le calendrier public de ForexFactory. Aucun nouveau signal n'est émis entre 10 minutes avant et 15 minutes après une annonce à fort impact (NFP, CPI, FOMC, BCE…) sur une devise du marché : USD pour l'or, les deux devises pour une paire. C'est le moment où le prix fait des allers-retours brutaux et où le spread s'élargit. Dans l'heure autour de l'annonce, le signal est envoyé avec un avertissement ⚠️. (Avant le 04/12/2026, le blocage durait de 30 min avant à 30 min après : il a fait rater une vente valide sur l'or le jour du NFP.) Ce filtre n'est pas backtesté, faute d'historique du calendrier. Le rapport horaire liste les annonces des 12 prochaines heures. Si le calendrier est indisponible, le bot continue sans ce filtre.

## Backtest
`python -m app.backtest` rejoue le bot sur l'historique Deriv avec exactement le même code que le bot en direct. Une analyse est faite toutes les 15 minutes, uniquement sur les bougies déjà clôturées. L'entrée est simulée 10 minutes après le signal, au prix de ce moment, avec un spread estimé (0,35 $ sur l'or, 1,2 pip sur l'EUR/USD). Si le prix a dépassé le seuil indiqué dans le message, le trade est ignoré.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.backtest --days 180             # règles actuelles
.venv/bin/python -m app.backtest --days 180 --compare   # compare plusieurs versions des règles
.venv/bin/python -m app.backtest --days 180 --save      # publie le résultat sur le dashboard
```

Les règles des signaux sont regroupées dans `STRATEGY` (`app/config.py`) et les versions comparées dans `VARIANTS` (`app/backtest.py`). Le workflow **Weekly backtest** relance le backtest chaque samedi et met à jour la section Backtest du dashboard.

**Autres paires testées (décembre 2026, 180 jours, mêmes règles)** : GBP/USD +4,0 R, AUD/USD +5,7 R, USD/CHF +2,3 R, USD/CAD +2,2 R, USD/JPY −0,5 R, GBP/JPY −8,0 R, EUR/JPY −8,1 R, soit −2,5 R sur 378 trades au total. Aucune n'est gagnante sur les deux moitiés de la période avec une marge suffisante : elles restent désactivées (`active: False` dans `ALL_MARKETS`, `app/config.py`). Pour en tester une autre : `python -m app.backtest --markets GBPUSD`.

Ce résultat invite aussi à la prudence sur l'or et l'EUR/USD : les règles ont été choisies sur ces deux marchés, et elles ne gagnent pas ailleurs. Le suivi des signaux en direct dira si leur avantage est réel.

**Stratégie range testée (décembre 2026, 180 jours)** : vendre sur une bougie de rejet en haut du range des 48 dernières bougies H1, acheter en bas, quand l'ADX H1 est sous 20 et l'ADX H4 sous 25. Résultats : or −10,0 R (16 trades, 12 % gagnants), EUR/USD −8,3 R, GBP/USD −2,1 R, AUD/USD −5,6 R, GBP/JPY −4,0 R, USD/JPY +6,7 R, EUR/JPY +29,8 R (presque entièrement sur la seconde moitié). Perdante sur la plupart des marchés : elle reste désactivée (`range_enabled` dans `STRATEGY`). Sur ces marchés, les bords de range cassent plus souvent qu'ils ne rejettent.

### Stratégie RSI (17/12/2026, 240 jours, or + EUR/USD)
Achat quand le RSI 14 repasse au-dessus du niveau bas à la clôture d'une bougie, vente quand il repasse sous le niveau haut. Stop au-delà de l'extrême des 6 dernières bougies, TP1 ≥ 2 R, TP2 à 3 R. « H4 aligné » : seulement dans le sens du H4. Les 6 versions ont été fixées avant de voir les résultats.

| Version | RSI seul : trades | RSI seul : total (1re / 2e moitié) | Avec le bot actuel : total | Pire baisse avec le bot |
|---|---|---|---|---|
| Bot actuel, sans RSI | – | – | +27,7 R | 13,4 R |
| H1 30/70 | 157 | +1,0 R (−1,2 / +2,1) | +31,3 R | 9,4 R |
| H1 30/70, H4 aligné | 14 | +1,2 R (+0,3 / +1,0) | +33,5 R | 11,7 R |
| H1 40/60, H4 aligné | 75 | +22,4 R (+9,1 / +13,2) | +29,7 R | 12,8 R |
| M15 30/70 | 341 | −5,9 R (−15,9 / +9,9) | +7,0 R | 34,1 R |
| M15 30/70, H4 aligné | 117 | +10,3 R (−3,5 / +13,8) | +35,7 R | 19,4 R |
| M15 40/60, H4 aligné | 300 | +1,5 R (−2,1 / +3,5) | +41,3 R | 28,7 R |

La seule version nettement gagnante seule sur les deux moitiés (H1 40/60, H4 aligné) a été rejouée sans changement sur 5 paires qui n'avaient pas servi à la choisir : GBP/USD +14,9 R, USD/CHF +2,3 R, USD/JPY −2,1 R, USD/CAD −7,8 R, AUD/USD −10,8 R, soit **−3,4 R sur 178 trades**. Son avantage n'est pas confirmé. Parmi les trades qui tiennent dans un compte de 200 $ (tous sur l'EUR/USD), elle donne +15,0 R sur 48 trades avec le bot, contre +16,2 R sur 39 sans elle. Le setup reste désactivé (`rsi_enabled` dans `STRATEGY`).

### Durée des trades et sortie (08/12/2026, 180 jours, or + EUR/USD)
Près de la moitié des trades se terminent par la fermeture automatique après 72 h, et ce sont eux qui font l'essentiel du gain. Pour vérifier que ce n'est pas un effet du délai choisi, la durée (`max_hours` dans `STRATEGY`) et le mode de sortie ont été testés :

| Version | Trades | Total | Moyenne par trade | Pire baisse |
|---|---|---|---|---|
| Fermeture après 24 h | 175 | +22,2 R | +0,13 R | 8,4 R |
| Fermeture après 48 h | 123 | +20,0 R | +0,16 R | 10,0 R |
| **Fermeture après 72 h (actuelle)** | 109 | **+26,1 R** | +0,24 R | 9,1 R |
| Fermeture après 120 h | 86 | +27,9 R | +0,32 R | 5,1 R |
| Fermeture après 240 h | 60 | +27,9 R | +0,47 R | 5,6 R |
| Tout fermer au TP1 | 115 | +8,3 R | +0,07 R | 10,2 R |
| Stop à l'entrée au TP1, tout au TP2 | 109 | +27,2 R | +0,25 R | 9,1 R |
| TP2 à 5 R | 105 | +22,0 R | +0,21 R | 9,9 R |

Le résultat reste positif quelle que soit la durée : l'avantage ne dépend pas du délai de 72 h. Il vient de la tendance qu'on laisse courir. Fermer tout au TP1 le fait presque disparaître (+8 R). **Ne ferme donc pas tes trades trop tôt.** Les 72 h sont gardées : une durée plus longue gagne un peu plus par trade, mais immobilise le capital plusieurs jours sans gain total supplémentaire.

Limite qui reste : sur cette période, 86 % des trades sont des ventes, pendant une longue baisse de l'or. Le comportement en marché haussier ou en range n'est pas encore mesuré.

### Petits gains sur l'or avec un petit compte (08/12/2026, 180 jours)
Méthode testée : or, 0.01 lot, une seule position, objectif et stop fixes de quelques dollars, entrée sur un repli M15 confirmé en M5, retard de 10 min et spread de 0,35 $ (variantes « petits gains or » de `VARIANTS`) :

| Stop / objectif (pour 0.01 lot) | Trades | Réussite | Total pour 0.01 lot | Compte de départ de 10 $ |
|---|---|---|---|---|
| 4 $ / 4 $ | 98 | 31 % | −38,7 $ | ruiné au 25e trade |
| 5 $ / 3 $ | 93 | 38 % | +7,5 $ (−7,0 $ sur la 1re moitié) | ruiné au 40e trade |
| 3 $ / 5 $ | 96 | 24 % | −67,9 $ | ruiné au 43e trade |
| 10 $ / 5 $ | 108 | 47 % | +34,7 $ (−7,0 $ sur la 1re moitié) | ruiné au 2e trade |

Aucune version ne gagne sur les deux moitiés de la période, et **toutes vident un compte de 10 $** : sur l'or, un mouvement de quelques dollars n'est que du bruit, et le spread mange une grosse part d'un gain de 3 $. Le backtest est un peu pessimiste (quand le stop et l'objectif sont touchés dans la même bougie M5, c'est le stop qui est retenu), mais pas au point de changer la conclusion. Le setup reste désactivé.

### Walk-forward (décembre 2026, 240 jours, or + EUR/USD)
`python -m app.backtest --days 240 --walk-forward` choisit, parmi 24 réglages (type de confirmation, TP1 à 1,5 ou 2 R, stop limité ou non à 2,5 ATR H1, limite de 2 pertes par jour ou non), le meilleur sur les 4 mois précédents, puis l'applique au mois suivant sans le modifier, et recommence. Chaque mois de test est donc « jamais vu » au moment du choix.

| Mois de test (à partir du) | Réglages choisis sur les 4 mois d'avant | Résultat du mois |
|---|---|---|
| 06/08/2026 | rejet M15, TP1 ≥ 1,5 R | +5,7 R (16 trades) |
| 05/09/2026 | rejet M15, TP1 ≥ 1,5 R | +6,9 R (19 trades) |
| 05/10/2026 | rejet M15, TP1 ≥ 2 R | +0,8 R (18 trades) |
| 04/11/2026 | rejet M15 ou BOS M5, TP1 ≥ 2 R | +9,3 R (20 trades) |
| **Total hors échantillon** | | **+22,7 R sur 73 trades, 56 % de gagnants, pire baisse 4 R** |

Les quatre mois sont gagnants alors que les réglages étaient choisis sans les connaître : l'avantage ne vient pas seulement d'un réglage trouvé après coup. Le résultat plus élevé des règles actuelles sur ces mêmes mois (+31,4 R) est en partie optimiste, puisqu'elles ont été choisies en connaissant cette période.

Autres conclusions : limiter le stop à 2,5 ATR H1 fait chuter le résultat (+38 R → +10 R sur 240 jours) et n'est pas retenu ; la limite de 2 pertes par jour ne change rien au backtest mais est gardée comme garde-fou.

Limites du backtest : Deriv ne fournit qu'un an d'historique en D1, donc l'EMA200 D1 est calculée sur moins de bougies au début de la période ; le spread réel varie (il s'élargit pendant les annonces) ; quelques mois de données donnent une estimation, pas une garantie.

## Skills Claude Code (`.claude/skills/`)
Trois skills du dépôt [tradermonty/claude-trading-skills](https://github.com/tradermonty/claude-trading-skills) (licence MIT, copiée dans `.claude/skills/LICENSE-claude-trading-skills`, commit `1a5bd05` du 10/12/2026). Elles servent quand tu travailles sur le bot avec Claude Code ; le bot lui-même n'en dépend que pour le bilan de qualité ci-dessous. Les tests des skills n'ont pas été copiés.

| Skill | Usage avec ce bot | Clé API |
|---|---|---|
| `backtest-expert` | Méthode de validation (tests de robustesse, frictions, walk-forward) et note du backtest | aucune |
| `technical-analyst` | Lecture d'images de graphiques (forex compris) : tendance, supports/résistances, scénarios. Lui donner les images H1/M15 du bot | aucune (son script optionnel demande FMP) |
| `market-news-analyst` | Revue des actualités des 10 derniers jours et de leur effet sur l'or et les devises (FOMC, BCE, géopolitique), par recherche web | aucune |

Non retenues : la majorité des skills vise les actions américaines et demande FMP, FINVIZ ou Alpaca. Le journal (`trader-memory-core`, `pre-trade-discipline-gate`, `drawdown-circuit-breaker`) suppose des thèses sur actions ; `app/risk.py` couvre déjà les garde-fous du compte.

### Bilan de qualité (`python -m app.backtest_review`)
Passe le résultat de `docs/data/backtest.json` au script de `backtest-expert`. Les R sont convertis en % du compte au risque de `ACCOUNT["risk_pct"]` (1 %), et le drawdown est la plus forte baisse de la somme des R. Le bilan ajoute ce que la skill ne voit pas : la part des trades prenables avec le compte de référence (`ACCOUNT`) au plus petit lot des signaux (0.01 lot ; 2 × 0.01 lot avec la sortie partielle). Le workflow **Weekly backtest** l'enregistre dans `backtest.json` (clé `quality`). `--live` fait le même bilan sur les signaux réels clôturés.

Résultat au 11/12/2026 (backtest de 180 jours) : **VALIDATION_REQUIRED**, note 56/100. Le blocage vient de la durée : la skill exige 5 ans d'historique, et Deriv n'en fournit qu'un. Elle signale aussi 10 réglages choisis par backtest (risque de sur-optimisation). Avec 2 × 0.01 lot : **0 trade sur 107** tenait dans 2 % de risque d'un compte de 20 $ ; avec 200 $ (4 $ de risque), **9 sur 107**, tous sur l'EUR/USD (+9,8 R), et **aucun sur l'or** (risque médian d'environ 100 $). Les signaux réels (2 trades) sont trop peu nombreux pour être jugés.

Le bilan ne change aucune règle de signal ni le test discret ICT/SMC.

## Assistant ICT / SMC (branche `feature/advanced-ict-smc`, en test, pas branché)

Moteur de détection à règles chiffrées (`app/smc.py`), trois stratégies indépendantes (`app/smc_strategies.py` : Trend Following, Liquidity Reversal, Breakout / Retest), score sur 100 et calcul du risque réel au lot minimum Deriv (`app/risk.py`). Les règles exactes sont écrites en tête de ces fichiers. **Ni Telegram ni le dashboard ne l'utilisent** : il tourne en test discret (voir plus bas) et ne sera branché que si les résultats le justifient.

Risque : pour chaque setup, risque à 0.01 lot = 0.01 × contrat × (distance entrée–stop + spread + glissement). Au-delà de 2 % du capital de référence (`ACCOUNT`, 200 $ soit 4 $ ; 20 $ soit 0,40 $ au début du test), le setup est marqué « HORS BUDGET – NE PAS TRADER AVEC LE CAPITAL ACTUEL », avec le capital nécessaire pour 1 % et 2 %. Le stop n'est jamais rapproché pour entrer dans le budget.

### Backtest du 09/12/2026 (`python -m app.backtest_smc`)
Or + EUR/USD, 10/05 → 09/12/2026 (limite de l'historique M5 Deriv), passage toutes les 15 minutes, bougies clôturées uniquement, entrée 5 min après le passage, spread 0,35 $ / 1,2 pip et glissement 0,10 $ / 0,2 pip, une seule position à la fois, 2 pertes par jour au plus. Seuil de score et mode de sortie choisis sur l'in-sample seulement (seuil +20, stop à l'entrée au TP1 puis TP2). Pas de filtre d'annonces (pas d'historique).

| Version | In-sample (10/05 → 24/08) | Validation (24/08 → 16/10) | Out-of-sample (16/10 → 09/12) |
|---|---|---|---|
| ICT / SMC, 3 moteurs ensemble | 29 trades, +8,1 R, PF 1,42 | 3 trades, −3,0 R | 16 trades, −1,2 R, PF 0,90 |
| Trend Following seul | 20 trades, +3,2 R | 2 trades, −2,0 R | 11 trades, +1,7 R |
| Liquidity Reversal seul | 11 trades, +2,9 R | 1 trade, −1,0 R | 10 trades, −1,7 R |
| Breakout / Retest seul | 0 trade (scores sous le seuil retenu) | 0 | 0 |
| Ancien bot (règles de main) | 67 trades, +10,0 R, PF 1,32 | 32 trades, +7,4 R, PF 1,48 | 33 trades, +11,0 R, PF 1,83 |

**Conclusion : aucun avantage démontré pour le moteur ICT / SMC.** Le réglage le meilleur en in-sample ne tient ni en validation ni en out-of-sample, et les échantillons sont trop petits pour conclure dans un sens ou dans l'autre. Les réglages plus permissifs (seuil −10 à +10) perdent dès l'in-sample. L'ancien bot reste meilleur sur les trois périodes.

Petit compte : le stop médian des setups ICT / SMC vaut environ 7 $ (or) et 0,66 $ (EUR/USD) à 0.01 lot, contre 23 $ (2 × 0.01 lot) pour l'ancien bot. Mais avec 20 $, seuls 7 trades sur 48 restaient sous 0,40 $ de risque (tous sur l'EUR/USD), pour −1,56 $ au total. **Aucune version testée ne permet de trader de façon rentable et mesurée avec 20 $.**

### Test discret pendant 8 semaines (`app/shadow.py`)
Le moteur ICT / SMC tourne à chaque passage du bot, **après** l'ancien bot et sans l'influencer. Il n'envoie aucun message, ne publie rien sur le dashboard et ne passe aucun ordre. Ses setups sont enregistrés dans `data/smc_shadow.json` (hors de `docs/`) pendant 56 jours, à partir du premier passage en ligne. Pour chaque setup, le fichier garde :
- marché, session, stratégie, sens ;
- entrée théorique (prix au passage + spread + glissement), SL, TP1, TP2 et la liquidité visée ;
- score détaillé, confirmations, justification et invalidation ;
- risque au lot minimum et capital nécessaire. Le rapport recalcule si chaque trade tient dans le budget du capital actuel (`ACCOUNT`) à partir de ce risque, pour juger tout le test avec le même capital ;
- conditions de marché (ATR M15 et H1, structure par unité de temps, biais de l'ancien bot, annonce proche) ;
- résultat et R obtenus pour trois sorties.

Protocole fixé avant la collecte, recopié dans le fichier (`protocol`) :
- **Règles figées** pendant 8 semaines : aucune retouche d'après les résultats observés. Toute modification devra être validée sur de nouvelles données.
- **Seuil** : un setup est enregistré au seuil de score de base de sa session. Le seuil +20 (choisi sur l'in-sample le 09/12/2026) est évalué séparément à partir du score enregistré.
- **Une position à la fois** : un seul setup ouvert par marché et par moteur. Les doublons sont comptés, pas enregistrés.
- **Sortie de référence** : stop à l'entrée au TP1 puis TP2. La sortie partielle et la sortie au TP1 sont mesurées aussi. Clôture au marché après 24 h.
- **Prudence** : si le stop et l'objectif sont touchés dans la même bougie M5, c'est le stop qui est retenu.

Une erreur dans ce test est journalisée (`::warning::` dans GitHub Actions) et n'empêche jamais l'ancien bot de fonctionner.

Rapport final (ou intermédiaire) : `python -m app.shadow_report --out rapport.md`. Il compare l'ancien bot (signaux réels de `docs/data/signals.json`) et le moteur ICT / SMC sur la même période : réussite, Profit Factor, expectancy en R, drawdown maximal, nombre de trades, par instrument, stratégie et session, et résultat pour le compte de référence. Sous 30 trades clôturés d'un côté, le rapport le signale : pas de conclusion statistique possible.

### Correctif du suivi des signaux (09/12/2026)
Une fois le TP1 atteint, le passage suivant relisait les bougies depuis l'entrée, y compris celles d'avant le TP1. Un passage au prix d'entrée *avant* le TP1 clôturait alors le trade à tort en « retour à l'entrée ». Seules les bougies qui suivent le TP1 comptent désormais. Le backtest n'était pas touché (chaque trade y est suivi en un seul appel). Les résultats déjà enregistrés en direct ne sont pas recalculés.

## Limites
- Les signaux sont indicatifs : vérifie toujours le prix sur ta plateforme avant d'entrer.
- GitHub peut retarder les exécutions programmées de plusieurs minutes, ou en sauter certaines.
- Un backtest positif sur quelques mois ne garantit pas les résultats futurs.
- La détection de structure et de FVG reste algorithmique et simplifiée par rapport à une lecture ICT/SMC humaine.
- Une analyse technique ne garantit aucun résultat financier.
