# XAUUSD Analysis Bot — GitHub Actions (gratuit)

Ce projet exécute une analyse XAUUSD chaque heure avec GitHub Actions et envoie le rapport sur Telegram. Il ne passe **aucun ordre** et ne demande aucun identifiant de compte Deriv.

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
7. Ouvre **Actions → XAUUSD hourly analysis → Run workflow** pour lancer un premier test.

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
Le projet utilise le WebSocket public Deriv, sans authentification, pour demander les symboles actifs et les bougies historiques. La sélection automatique Gold/XAU doit être vérifiée au premier lancement. Si besoin, ajoute une variable de dépôt `DERIV_SYMBOL` avec le symbole exact confirmé dans le log `Symboles Gold possibles`.

Documentation officielle :
- https://developers.deriv.com/docs/data/active-symbols/
- https://developers.deriv.com/docs/data/ticks-history/

## Limites de cette première version
- EMA 20/50/200, RSI 14, MACD, ATR 14.
- Détection simplifiée de structure locale et FVG ; ce n'est pas une suite ICT/SMC institutionnelle complète.
- Pas de niveaux d'entrée, SL ou TP automatiques dans cette version.
- Les bougies en formation sont exclues des calculs.
- Les horaires GitHub Actions ne sont pas garantis à la minute exacte.
- Une analyse technique ne garantit aucun résultat financier.
