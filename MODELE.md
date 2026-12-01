# Comment l'agent calcule ses probabilités

Ce document est le « mode d'emploi » de l'agent. Il décrit les données utilisées, les formules et chaque coefficient. Il indique aussi pourquoi chaque coefficient a été gardé ou écarté. Les valeurs se règlent dans `config.yaml`.

---

## 1. Les données

| Source | Ce qu'on en tire | Clé |
|---|---|---|
| **ESPN** (gratuit) | Calendrier et scores des 36 championnats. Penalties sifflés dans le temps réglementaire, qu'ils soient marqués, ratés ou arrêtés. Commentaire minute par minute : chaque tir et sa zone, qui obtient le penalty, qui le concède, qui le tire. Compositions et stats d'équipe. | aucune |
| **football-data.org** | Arbitre des 10 grandes compétitions (ESPN ne le donne pas toujours) | `FOOTBALL_DATA_KEY` |
| **API-Football** | Utilisée automatiquement si le plan est payant : xG officiels, blessés, compos avant match. Le plan gratuit s'arrête à la saison 2024. | `API_FOOTBALL_KEY` |

On ne garde que la **saison en cours** et la **saison dernière**.

**xG « maison ».** FBref a perdu ses statistiques avancées le 20/01/2026, et Understat ne couvre que 6 championnats. L'agent calcule donc un xG pour chaque tir à partir de sa description : environ 0,33 à bout portant, 0,11 dans l'axe de la surface, 0,055 sur les côtés de la surface et 0,03 hors de la surface. Une tête vaut ×0,55.

---

## 2. Poids de chaque match

```
poids = poids_saison × 0,5^(âge_du_match / demi-vie)
```

| Coefficient | Valeur | Testé | Résultat |
|---|---|---|---|
| `prev_season_weight` | **0,5** : cette saison compte 2× plus que la saison dernière | 0,3 · 0,5 · 0,714 (= 1 contre 1,4) · 1 | 0,5 est le meilleur. 1 contre 1,4 est un peu moins bon. |
| `half_life_days` | **365 jours** | aucune · 365 · 180 · 90 | Un léger gain. 90 jours est nettement moins bon, trop instable. |

Au total, un match d'il y a un an pèse environ ¼ d'un match récent de cette saison.

---

## 3. « Penalty dans le match »

Le nombre de penalties attendu pour chaque équipe :

```
λ_dom = taux_ligue × part_dom × OBTIENT(dom) × CONCÈDE(ext) × ARBITRE × NIVEAU^(+β/2)
λ_ext = taux_ligue × (1−part_dom) × OBTIENT(ext) × CONCÈDE(dom) × ARBITRE × NIVEAU^(−β/2)
P(au moins un penalty) = 1 − exp(−(λ_dom + λ_ext))
```

- **taux_ligue** et **part_dom** : moyenne de penalties par match dans la compétition, et part qui va à l'équipe qui reçoit (environ 57 %). C'est ici qu'entre le **type de compétition** (championnat ou coupe d'Europe).
- **OBTIENT / CONCÈDE** : penalties obtenus ou concédés par l'équipe, comparés à ce qu'on attendrait vu ses adversaires et ses arbitres. Ils sont lissés avec `team_prior` = 60, et partent d'une valeur de départ :
  - **présence dans la surface** (`box_gamma` = 1) : une équipe qui tire 2× plus que la moyenne dans la surface adverse part avec un facteur 2, sauf si ses penalties réels disent autre chose ;
  - **domicile / extérieur** (`venue_mix` = 0,5) : les facteurs sont à moitié séparés selon que l'équipe joue chez elle ou dehors.
- **ARBITRE** : penalties sifflés comparés à ce qu'on attendrait, lissé avec `referee_prior` = 25.
- **NIVEAU** (`dominance_beta` = 1,5) : rapport des buts attendus des deux équipes, issu du modèle de buts. Un gros favori obtient plus de penalties et l'outsider moins. **C'est le coefficient qui apporte le plus.**
- **`shrink` = 1,25** : correction finale de l'écart à la moyenne, réglée sur les données.

### Coefficients testés et écartés

| Idée | Coefficient | Pourquoi écarté |
|---|---|---|
| Effectif : changements d'une saison à l'autre | `continuity_eta` | Aucun gain mesurable |
| Mois de la rencontre | `month_tau` | Moins bon (bruit) |
| xG | `xg_gamma` | N'apporte rien de plus que la présence dans la surface |
| Absence du joueur qui obtient ou concède le plus | `player_kappa` | Aucun gain, car les compositions ne sont connues qu'après le match |

Ces coefficients restent dans le code. L'auto-réglage du lundi les réactivera s'ils deviennent utiles.

---

## 4. « Équipe qui marque sur penalty »

```
P(équipe marque sur penalty) = 1 − exp(−λ_équipe × réussite)
```

**réussite** : taux de réussite du **tireur habituel** s'il joue encore (lissé avec 8 penalties fictifs). Sinon, celui de l'équipe (lissé avec 15). La moyenne est d'environ 78 %.

---

## 5. « L'équipe marque » et « Les deux équipes marquent »

Modèle séparé :

```
buts attendus de l'équipe = buts_ligue × part × ATTAQUE × DÉFENSE adverse
P(les deux marquent) = P(dom marque) × P(ext marque)
```

Le résultat est ensuite recalibré sur les données (coefficients `btts_a`, `btts_b`).

| Coefficient | Valeur | Résultat |
|---|---|---|
| `team_prior` | 30 | réglé |
| `half_life_days` | 180 | gain minime |
| `xg_gamma`, `venue_mix` | 0 | sans gain, ou moins bon |

« L'équipe marque » est fiable (+2,3 % de précision par rapport à la moyenne). « Les deux marquent » ne fait pas mieux que la moyenne : il est affiché seulement comme info.

---

## 6. Résultats du test sur novembre 2026

Chaque coefficient a été réglé sur les 8 semaines **avant** novembre, puis mesuré sur novembre (1 083 matchs).

| Étape | Gain par rapport à la moyenne | 10 % les plus probables : réel (prévu) |
|---|---|---|
| Version précédente | +0,08 % | 34 % (33 %) |
| + présence dans la surface | +0,14 % | 36 % (34 %) |
| + ancienneté des matchs | +0,19 % | 35 % (33 %) |
| + domicile / extérieur | +0,27 % | 38 % (34 %) |
| **+ écart de niveau (version actuelle)** | **+0,48 %** | **39 % (37 %)** |

L'amélioration se voit **à la fois** sur les 8 semaines de réglage et sur novembre. C'est le signe qu'elle n'est pas due au hasard.

---

## 7. Maintenance automatique

- **Chaque jour** : collecte des nouveaux matchs, pronostics, message Telegram.
- **Chaque lundi** : backtest et auto-réglage. Les réglages trouvés remplacent ceux de ce fichier.
- **À la demande** : Actions → « Expérience coefficients » refait toute l'étude ci-dessus sur la période de ton choix.
