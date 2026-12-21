## Ce que chaque coefficient apporte — test sur 2026-11-23 → 2026-12-20

Chaque coefficient est réglé sur les 8 semaines précédant la période (sans voir la période), puis le modèle cumulé est mesuré sur la période.

### Penalty dans le match

| Étape | Coefficient retenu | Gain vs moyenne | 10 % + probables : réel (prévu) | Matchs ≥33 % | Matchs ≥35 % | Équipe marque sur pen. |
|---|---|---|---|---|---|---|
| Version actuelle | — | -0.15 % | 28 % (36 %) | 77 → 32 % | 47 → 32 % | +0.58 % |
| + présence dans la surface | inchangé | -0.15 % | 28 % (36 %) | 77 → 32 % | 47 → 32 % | +0.58 % |
| + poids des saisons | prev_season_weight=0.3 | -0.17 % | 28 % (35 %) | 77 → 31 % | 42 → 31 % | +0.57 % |
| + ancienneté des matchs | half_life_days=None | -0.18 % | 29 % (36 %) | 83 → 31 % | 51 → 31 % | +0.52 % |
| + effectif (continuité) | inchangé | -0.18 % | 29 % (36 %) | 83 → 31 % | 51 → 31 % | +0.52 % |
| + domicile / extérieur | inchangé | -0.18 % | 29 % (36 %) | 83 → 31 % | 51 → 31 % | +0.52 % |
| + mois de la rencontre | inchangé | -0.18 % | 29 % (36 %) | 83 → 31 % | 51 → 31 % | +0.52 % |
| + écart de niveau | dominance_beta=0.5 | -0.15 % | 27 % (35 %) | 75 → 33 % | 36 → 42 % | +0.58 % |
| + xG | inchangé | -0.15 % | 27 % (35 %) | 75 → 33 % | 36 → 42 % | +0.58 % |

### Buts (l'équipe marque / les deux marquent)

| Étape | Coefficient retenu | L'équipe marque : gain | Les 2 marquent : gain | 2 marquent, 10 % + probables : réel (prévu) |
|---|---|---|---|---|
| Version actuelle | — | +2.62 % | +0.39 % | 65 % (65 %) |
| + xG | inchangé | +2.62 % | +0.39 % | 65 % (65 %) |
| + domicile / extérieur | inchangé | +2.62 % | +0.39 % | 65 % (65 %) |
| + ancienneté des matchs | inchangé | +2.62 % | +0.39 % | 65 % (65 %) |
| + poids des saisons | inchangé | +2.62 % | +0.39 % | 65 % (65 %) |

### Poids de la saison dernière (log-loss sur les 8 semaines avant la période, plus bas = mieux)

- saison dernière = 0.3 : 0.54245
- saison dernière = 0.5 (1 vs 2) : 0.54247
- saison dernière = 0.714 (ta proposition : 1 vs 1,4) : 0.54262
- saison dernière = 1.0 (même poids) : 0.54288

**Réglages finaux penalties** : `{'team_prior': 60, 'referee_prior': 25, 'prev_season_weight': 0.3, 'half_life_days': None, 'box_gamma': 0.0, 'venue_mix': 0.0, 'dominance_beta': 0.5, 'dominance_cap': 1.2, 'continuity_eta': 0.0, 'month_tau': 0.0, 'xg_gamma': 1.0, 'player_kappa': 0.0, 'shrink': 1.25}`

**Réglages finaux buts** : `{'team_prior': 30, 'shrink': 1.0, 'half_life_days': 90.0, 'xg_gamma': 1.0, 'venue_mix': 0.0, 'prev_season_weight': 1.0, 'btts_a': 0.12346098858539943, 'btts_b': 0.6050712651281792}`
