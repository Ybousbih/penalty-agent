## Ce que chaque coefficient apporte — test sur 2026-11-09 → 2026-12-06

Chaque coefficient est réglé sur les 8 semaines précédant la période (sans voir la période), puis le modèle cumulé est mesuré sur la période.

### Penalty dans le match

| Étape | Coefficient retenu | Gain vs moyenne | 10 % + probables : réel (prévu) | Matchs ≥33 % | Matchs ≥35 % | Équipe marque sur pen. |
|---|---|---|---|---|---|---|
| Version actuelle | — | +0.38 % | 40 % (37 %) | 70 → 41 % | 49 → 45 % | +0.13 % |
| + présence dans la surface | box_gamma=0.5 | +0.55 % | 40 % (36 %) | 63 → 41 % | 42 → 48 % | +0.40 % |
| + poids des saisons | prev_season_weight=0.714 | +0.55 % | 42 % (36 %) | 65 → 40 % | 42 → 48 % | +0.39 % |
| + ancienneté des matchs | inchangé | +0.55 % | 42 % (36 %) | 65 → 40 % | 42 → 48 % | +0.39 % |
| + effectif (continuité) | inchangé | +0.55 % | 42 % (36 %) | 65 → 40 % | 42 → 48 % | +0.39 % |
| + domicile / extérieur | venue_mix=1.0 | +0.56 % | 41 % (36 %) | 70 → 43 % | 47 → 43 % | +0.46 % |
| + mois de la rencontre | inchangé | +0.56 % | 41 % (36 %) | 70 → 43 % | 47 → 43 % | +0.46 % |
| + écart de niveau | dominance_beta=1.0 | +0.40 % | 39 % (35 %) | 62 → 42 % | 41 → 46 % | +0.63 % |
| + xG | xg_gamma=0.5 | +0.21 % | 38 % (36 %) | 69 → 39 % | 47 → 47 % | +0.47 % |

### Buts (l'équipe marque / les deux marquent)

| Étape | Coefficient retenu | L'équipe marque : gain | Les 2 marquent : gain | 2 marquent, 10 % + probables : réel (prévu) |
|---|---|---|---|---|
| Version actuelle | — | +1.75 % | +0.13 % | 61 % (64 %) |
| + xG | xg_gamma=1.0 | +1.50 % | +0.31 % | 67 % (65 %) |
| + domicile / extérieur | inchangé | +1.50 % | +0.31 % | 67 % (65 %) |
| + ancienneté des matchs | half_life_days=90.0 | +1.62 % | +0.37 % | 66 % (64 %) |
| + poids des saisons | prev_season_weight=0.714 | +1.58 % | +0.36 % | 65 % (65 %) |

### Poids de la saison dernière (log-loss sur les 8 semaines avant la période, plus bas = mieux)

- saison dernière = 0.3 : 0.52707
- saison dernière = 0.5 (1 vs 2) : 0.52694
- saison dernière = 0.714 (ta proposition : 1 vs 1,4) : 0.52694
- saison dernière = 1.0 (même poids) : 0.52704

**Réglages finaux penalties** : `{'team_prior': 60, 'referee_prior': 25, 'prev_season_weight': 0.714, 'half_life_days': 365.0, 'box_gamma': 0.5, 'venue_mix': 1.0, 'dominance_beta': 1.0, 'dominance_cap': 1.2, 'continuity_eta': 0.0, 'month_tau': 0.0, 'xg_gamma': 0.5, 'player_kappa': 0.0, 'shrink': 1.25}`

**Réglages finaux buts** : `{'team_prior': 30, 'shrink': 1.0, 'half_life_days': 90.0, 'xg_gamma': 1.0, 'venue_mix': 0.0, 'prev_season_weight': 0.714, 'btts_a': 0.18129559084415783, 'btts_b': 0.5071113308251733}`
