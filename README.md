# ⚽ Agent Penalty

Chaque matin, l'agent analyse les matchs des **36 prochaines heures** sur une quarantaine de championnats et coupes d'Europe. Il calcule la probabilité qu'au moins un penalty soit sifflé et t'envoie sur **Telegram** les matchs les plus probables, avec la **cote juste** à comparer à celle de ton bookmaker.

Il tourne tout seul sur **GitHub Actions** (gratuit). Tu n'as besoin ni d'ordinateur allumé ni de serveur.

---

> 📘 **Le détail des calculs et de chaque coefficient est dans [MODELE.md](MODELE.md).**

## Ce que fait l'agent

1. **Collecte** : calendrier, résultats, penalties (marqués, ratés ou arrêtés) et arbitre de chaque match, **saison en cours + saison dernière**. Tout est gardé en mémoire et un match terminé n'est jamais retéléchargé.
   - Source par défaut : **données publiques d'ESPN**, gratuites et **sans clé**.
   - Source alternative : API-Football (clé requise), via `source: api-football` dans `config.yaml`.
2. **Comptage** des penalties sifflés dans le temps réglementaire (90' + arrêts de jeu). Les tirs au but, les prolongations et les penalties annulés par la VAR ne comptent pas.
3. **Modèle** : pour chaque match à venir, il combine
   - le taux de penalties du championnat,
   - la capacité de chaque équipe à **obtenir** des penalties,
   - la tendance de chaque équipe à en **concéder**,
   - le profil de **l'arbitre** (dès qu'il est désigné),
   - l'avantage du terrain.

   La saison en cours pèse plus lourd que la saison dernière. Une équipe ou un arbitre avec peu de matchs reste proche de la moyenne, pour éviter de s'emballer sur 2 ou 3 penalties isolés.
4. **Rapport Telegram** + fichiers CSV et Markdown dans le dossier `reports/` du dépôt.
5. **Chaque lundi**, un **auto-réglage** : l'agent re-teste chaque coefficient (surface, ancienneté, domicile/extérieur, écart de niveau, effectif, mois, xG…) sur les semaines précédentes, garde ce qui améliore les prédictions et t'envoie le bilan sur Telegram.
6. **Bilan des picks** : il suit ses propres pronostics et t'indique le taux de réussite réel sur 30 jours.
7. **Autres paris** donnés pour chaque match :
   - ⚽ **quelle équipe marque sur penalty** (probabilité par équipe, en tenant compte du taux de réussite de ses tireurs), avec un top 5 du jour ;
   - 🎯 **chaque équipe marque-t-elle ?** et 🥅 **les deux équipes marquent** (modèle attaque/défense). Le classement « les deux équipes marquent » est désactivé par défaut (`top_n_btts: 0`), car au test de novembre 2026 il ne faisait pas mieux que la moyenne.

### Exemple de message

```
1. OM – Lens
   Ligue 1 · mer. 21:00
   🎯 47 % · cote juste 2.13 · moy. ligue 31 %
   ⚽ Pen. marqué : OM 24 % · Lens 12 %
   🥅 Les 2 marquent 54 % · dom. marque 78 % · ext. marque 62 %
   👨‍⚖️ Turpin ×1.32 (14 pen. en 31 m.) · OM obtient ×1.25 · Lens concède ×1.10
```

- **47 %** : probabilité qu'il y ait au moins un penalty dans le match.
- **Cote juste 2.13** (= 1 / 0,47) : **ne parie que si ton bookmaker propose plus** (2,40 par exemple). En dessous, le pari est perdant sur le long terme.
- **×1.32** : cet arbitre siffle 32 % de penalties de plus que la moyenne, une fois corrigé des équipes qu'il a arbitrées.

---

## Installation depuis ton téléphone Android (≈ 10 min)

> Astuce : pour les pages GitHub, ouvre Chrome et coche **⋮ → Version pour ordinateur**. Les réglages ne sont pas accessibles dans l'appli GitHub.

Avec la source ESPN (par défaut), **aucune clé API n'est nécessaire**. Il te faut seulement un bot Telegram pour recevoir les messages.

### 1. Bot Telegram
1. Dans Telegram, ouvre **@BotFather**, envoie `/newbot` et choisis un nom. Il te donne un **token** (du type `123456:ABC...`).
2. Ouvre ton nouveau bot et envoie-lui **« bonjour »** (obligatoire, sinon il ne peut pas t'écrire).
3. Pour obtenir ton **chat_id**, écris à **@userinfobot** : il te répond avec ton « Id » (un nombre).

### 2. Secrets (tes clés, jamais visibles dans le code)
Dans ton dépôt `penalty-agent` : **Settings → Secrets and variables → Actions → New repository secret**. Crée ces secrets :

| Nom | Valeur |
|---|---|
| `TELEGRAM_BOT_TOKEN` | le token donné par BotFather |
| `TELEGRAM_CHAT_ID` | ton Id donné par @userinfobot |
| `API_FOOTBALL_KEY` | *(seulement si tu passes à la source API-Football)* |

### 3. C'est tout
L'agent tourne **tous les jours à 7h41** (8h41 en été) sur les serveurs de GitHub, même téléphone éteint.
Pour le lancer tout de suite : onglet **Actions → Agent Penalty → Run workflow**.

### Tester sur une période passée
Onglet **Actions → Test sur une période → Run workflow**, puis choisis les dates. Le résultat apparaît dans le dossier `reports/` du dépôt, et sur Telegram si le bot est configuré.

---

## Partager le bot avec d'autres personnes

N'importe qui peut s'abonner : il suffit d'ouvrir **t.me/Penalty_direct_bot** et d'appuyer sur **Démarrer** (`/start`).
- Le bot vérifie ses messages **toutes les heures** : le nouvel abonné reçoit un message de bienvenue et les derniers pronostics.
- Ensuite il reçoit les pronostics **chaque matin**, comme toi.
- `/pronos` renvoie les derniers pronostics, `/stop` désabonne.
- La liste des abonnés est dans `abonnes/abonnes.json` (dépôt privé).
- Les bilans techniques (auto-réglage du lundi, backtests) ne sont envoyés **qu'à toi**.

Autre option, sans abonnement : crée une **chaîne Telegram**, ajoute le bot comme administrateur, et mets l'identifiant de la chaîne (ex. `@ma_chaine`) dans le secret `TELEGRAM_CHAT_ID`, séparé de ton Id par une virgule (`123456789,@ma_chaine`).

## Personnaliser (`config.yaml`)

| Réglage | Rôle | Défaut |
|---|---|---|
| `hours_ahead` | fenêtre des matchs analysés | 36 h |
| `min_probability` | seuil « fort potentiel » | 0.35 |
| `top_n` | nombre max de matchs envoyés | 15 |
| `previous_season_weight` | poids de la saison dernière | 0.6 (remplacé par l'auto-réglage) |
| `leagues` | championnats suivis (id API-Football) | ~40 ligues |

**Deuxième passage dans la journée** (utile car les arbitres sont souvent désignés la veille ou le jour du match) : dans `.github/workflows/agent.yml`, ajoute sous `schedule:` la ligne `- cron: "41 14 * * *"`.

**Ajouter un championnat** : ajoute une ligne avec son identifiant ESPN (visible dans l'adresse des pages ESPN, par exemple `fra.1` pour la Ligue 1). Un identifiant inconnu est signalé sur Telegram et ignoré.

---

## À savoir avant de parier

- Un penalty est sifflé dans environ **un match sur quatre** selon les championnats. C'est un événement rare et très aléatoire : même un « 50 % » rate une fois sur deux.
- Les bookmakers ont leurs propres modèles. L'avantage ne vient que des matchs où **leur cote dépasse la cote juste**, et un petit avantage ne se voit que sur des **centaines** de paris.
- Regarde le **backtest du lundi** et le **bilan 30 jours** : si le taux réel reste sous les probabilités annoncées, baisse ta confiance ou monte le seuil.
- Mise uniquement ce que tu peux perdre. En cas de besoin : Joueurs Info Service, 09 74 75 13 13 (appel non surtaxé).

---

## Commandes (si tu le lances ailleurs, ex. Termux ou PC)

```bash
pip install -r requirements.txt
export API_FOOTBALL_KEY=... TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=...
python -m agent run                 # collecte + pronostics + Telegram
python -m agent run --no-sync       # pronostics sur les données déjà téléchargées
python -m agent sync                # collecte seule + bilan des données par ligue
python -m agent backtest --tune     # backtest + auto-réglage
python -m agent backtest --from 2026-11-01 --to 2026-11-30 --csv novembre.csv
python -m agent status              # quota restant
python -m agent telegram-id         # retrouver ton chat_id
python -m pytest tests/             # tests (données simulées)
```
