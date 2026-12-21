## Ce que chaque coefficient apporte — test sur 2026-11-23 → 2026-12-20

Chaque coefficient est réglé sur les 8 semaines précédant la période (sans voir la période), puis le modèle cumulé est mesuré sur la période.

### Penalty dans le match

| Étape | Coefficient retenu | Gain vs moyenne | 10 % + probables : réel (prévu) | Matchs ≥33 % | Matchs ≥35 % | Équipe marque sur pen. |
|---|---|---|---|---|---|---|
| Version actuelle | — | +0.02 % | 31 % (36 %) | 91 → 32 % | 57 → 35 % | +0.75 % |
| + présence dans la surface | box_gamma=0.0 | +0.26 % | 28 % (35 %) | 77 → 34 % | 48 → 38 % | +0.93 % |
| + poids des saisons | prev_season_weight=0.5 | +0.23 % | 27 % (35 %) | 74 → 34 % | 44 → 36 % | +0.92 % |
| + ancienneté des matchs | inchangé | +0.23 % | 27 % (35 %) | 74 → 34 % | 44 → 36 % | +0.92 % |
| + effectif (continuité) | inchangé | +0.23 % | 27 % (35 %) | 74 → 34 % | 44 → 36 % | +0.92 % |
| + domicile / extérieur | venue_mix=0.0 | +0.20 % | 27 % (34 %) | 63 → 35 % | 32 → 38 % | +0.81 % |
| + mois de la rencontre | inchangé | +0.20 % | 27 % (34 %) | 63 → 35 % | 32 → 38 % | +0.81 % |
| + écart de niveau | inchangé | +0.20 % | 27 % (34 %) | 63 → 35 % | 32 → 38 % | +0.81 % |
| + xG | xg_gamma=1.0 | -0.15 % | 28 % (36 %) | 77 → 32 % | 47 → 32 % | +0.58 % |

### Buts (l'équipe marque / les deux marquent)

| Étape | Coefficient retenu | L'équipe marque : gain | Les 2 marquent : gain | 2 marquent, 10 % + probables : réel (prévu) |
|---|---|---|---|---|
| Version actuelle | — | +2.63 % | +0.40 % | 63 % (65 %) |
| + xG | inchangé | +2.63 % | +0.40 % | 63 % (65 %) |
| + domicile / extérieur | inchangé | +2.63 % | +0.40 % | 63 % (65 %) |
| + ancienneté des matchs | inchangé | +2.63 % | +0.40 % | 63 % (65 %) |
| + poids des saisons | prev_season_weight=1.0 | +2.62 % | +0.39 % | 65 % (65 %) |

### Poids de la saison dernière (log-loss sur les 8 semaines avant la période, plus bas = mieux)

- saison dernière = 0.3 : 0.54291
- saison dernière = 0.5 (1 vs 2) : 0.54283
- saison dernière = 0.714 (ta proposition : 1 vs 1,4) : 0.54287
- saison dernière = 1.0 (même poids) : 0.54301

**Réglages finaux penalties** : `{'team_prior': 60, 'referee_prior': 25, 'prev_season_weight': 0.5, 'half_life_days': 365.0, 'box_gamma': 0.0, 'venue_mix': 0.0, 'dominance_beta': 1.0, 'dominance_cap': 1.2, 'continuity_eta': 0.0, 'month_tau': 0.0, 'xg_gamma': 1.0, 'player_kappa': 0.0, 'shrink': 1.25}`

**Réglages finaux buts** : `{'team_prior': 30, 'shrink': 1.0, 'half_life_days': 90.0, 'xg_gamma': 1.0, 'venue_mix': 0.0, 'prev_season_weight': 1.0, 'btts_a': 0.12346098858539943, 'btts_b': 0.6050712651281792}`
