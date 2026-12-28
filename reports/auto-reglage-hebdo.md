## Ce que chaque coefficient apporte — test sur 2026-11-30 → 2026-12-27

Chaque coefficient est réglé sur les 8 semaines précédant la période (sans voir la période), puis le modèle cumulé est mesuré sur la période.

### Penalty dans le match

| Étape | Coefficient retenu | Gain vs moyenne | 10 % + probables : réel (prévu) | Matchs ≥33 % | Matchs ≥35 % | Équipe marque sur pen. |
|---|---|---|---|---|---|---|
| Version actuelle | — | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + présence dans la surface | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + poids des saisons | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + ancienneté des matchs | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + effectif (continuité) | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + domicile / extérieur | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + mois de la rencontre | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + écart de niveau | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |
| + xG | inchangé | -0.22 % | 31 % (36 %) | 66 → 33 % | 35 → 26 % | +0.91 % |

### Buts (l'équipe marque / les deux marquent)

| Étape | Coefficient retenu | L'équipe marque : gain | Les 2 marquent : gain | 2 marquent, 10 % + probables : réel (prévu) |
|---|---|---|---|---|
| Version actuelle | — | +3.03 % | +0.58 % | 68 % (63 %) |
| + xG | inchangé | +3.03 % | +0.58 % | 68 % (63 %) |
| + domicile / extérieur | inchangé | +3.03 % | +0.58 % | 68 % (63 %) |
| + ancienneté des matchs | inchangé | +3.03 % | +0.58 % | 68 % (63 %) |
| + poids des saisons | inchangé | +3.03 % | +0.58 % | 68 % (63 %) |

### Poids de la saison dernière (log-loss sur les 8 semaines avant la période, plus bas = mieux)

- saison dernière = 0.3 : 0.54574
- saison dernière = 0.5 (1 vs 2) : 0.54578
- saison dernière = 0.714 (ta proposition : 1 vs 1,4) : 0.54592
- saison dernière = 1.0 (même poids) : 0.54616

**Réglages finaux penalties** : `{'team_prior': 60, 'referee_prior': 25, 'prev_season_weight': 0.3, 'half_life_days': 365.0, 'box_gamma': 0.0, 'venue_mix': 0.0, 'dominance_beta': 1.0, 'dominance_cap': 1.2, 'continuity_eta': 0.0, 'month_tau': 0.0, 'xg_gamma': 1.0, 'player_kappa': 0.0, 'shrink': 1.25}`

**Réglages finaux buts** : `{'team_prior': 30, 'shrink': 1.0, 'half_life_days': 90.0, 'xg_gamma': 1.0, 'venue_mix': 0.0, 'prev_season_weight': 1.0, 'btts_a': 0.12370367787002627, 'btts_b': 0.552431328602478}`
