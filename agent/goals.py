"""Modèle de buts : « l'équipe marque-t-elle ? » et « les deux équipes marquent ».

Buts de chaque équipe ~ Poisson :
  λ_dom = buts_ligue × part_dom × attaque(dom) × défense(ext)
  λ_ext = buts_ligue × (1-part_dom) × attaque(ext) × défense(dom)
  P(équipe marque) = 1 - exp(-λ)      P(les deux marquent) = P(dom) × P(ext)

Même principe que le modèle penalty : saison en cours + saison dernière,
lissage vers la moyenne pour les équipes avec peu de matchs.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass


@dataclass
class GoalPrediction:
    lam_home: float
    lam_away: float
    prob_home_scores: float
    prob_away_scores: float
    prob_btts: float
    prob_btts_league: float
    prob_over25: float


def _poisson_cdf(k: int, lam: float) -> float:
    return sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(k + 1))


class GoalModel:
    def __init__(self, prev_season_weight: float = 0.5, team_prior: float = 12.0,
                 league_prior_matches: float = 60.0, iterations: int = 5,
                 min_factor: float = 0.3, max_factor: float = 3.0, shrink: float = 1.0,
                 btts_a: float = 0.0, btts_b: float = 1.0, xg_gamma: float = 0.0,
                 venue_mix: float = 0.0, half_life_days: float | None = None):
        self.xg_gamma, self.venue_mix, self.half_life = xg_gamma, venue_mix, half_life_days
        self.btts_a, self.btts_b = btts_a, btts_b  # recalibration « les 2 marquent » (Platt)
        self.shrink = shrink  # <1 : rapproche les prévisions de la moyenne de la ligue
        self.prev_w = prev_season_weight
        self.team_prior = team_prior
        self.league_prior = league_prior_matches
        self.iterations = iterations
        self.min_f, self.max_f = min_factor, max_factor

    def _clamp(self, x):
        return min(self.max_f, max(self.min_f, x))

    def fit(self, matches) -> "GoalModel":
        ms = [m for m in matches if m.home_goals is not None and m.away_goals is not None]
        cur = {}
        for m in ms:
            cur[m.league_id] = max(cur.get(m.league_id, -1), m.season)
        from .model import _day, ratio_priors
        ref_day = max((_day(m.kickoff) for m in ms), default=0)
        data = []
        for m in ms:
            c = cur[m.league_id]
            w = 1.0 if m.season == c else (self.prev_w if m.season == c - 1 else 0.0)
            if w and self.half_life:
                w *= 0.5 ** ((ref_day - _day(m.kickoff)) / self.half_life)
            if w > 0:
                data.append((m, w))
        pa_, pd_ = ratio_priors(data, "home_xg", "away_xg", self.xg_gamma) if self.xg_gamma else ({}, {})
        tw = sum(w for _, w in data) or 1.0
        g_rate = sum(w * (m.home_goals + m.away_goals) for m, w in data) / tw if data else 2.6
        g_share = (sum(w * m.home_goals for m, w in data) / (g_rate * tw)) if data and g_rate else 0.55
        lw, lg, lh = defaultdict(float), defaultdict(float), defaultdict(float)
        for m, w in data:
            lw[m.league_id] += w
            lg[m.league_id] += w * (m.home_goals + m.away_goals)
            lh[m.league_id] += w * m.home_goals
        k = self.league_prior
        self.base = {L: (lg[L] + k * g_rate) / (lw[L] + k) for L in lw}
        self.share = {L: (lh[L] + 20 * g_share) / (lg[L] + 20) for L in lw}
        self.g_rate, self.g_share = g_rate, g_share
        att, dfn = {}, {}

        def mus(m):
            b, s = self.base[m.league_id], self.share[m.league_id]
            return (b * s * att.get(m.home_id, 1.0) * dfn.get(m.away_id, 1.0),
                    b * (1 - s) * att.get(m.away_id, 1.0) * dfn.get(m.home_id, 1.0))

        for _ in range(self.iterations):
            A, E = defaultdict(float), defaultdict(float)
            for m, w in data:
                mh, ma = mus(m)
                A[m.home_id] += w * m.home_goals
                E[m.home_id] += w * mh / att.get(m.home_id, 1.0)
                A[m.away_id] += w * m.away_goals
                E[m.away_id] += w * ma / att.get(m.away_id, 1.0)
            att = {t: self._clamp((A[t] + self.team_prior * pa_.get(t, 1.0)) / (E[t] + self.team_prior)) for t in E}
            C, E = defaultdict(float), defaultdict(float)
            for m, w in data:
                mh, ma = mus(m)
                C[m.away_id] += w * m.home_goals
                E[m.away_id] += w * mh / dfn.get(m.away_id, 1.0)
                C[m.home_id] += w * m.away_goals
                E[m.home_id] += w * ma / dfn.get(m.home_id, 1.0)
            dfn = {t: self._clamp((C[t] + self.team_prior * pd_.get(t, 1.0)) / (E[t] + self.team_prior)) for t in E}
        self.att, self.dfn = att, dfn
        self.venue = {}
        if self.venue_mix:
            acc = defaultdict(lambda: [0.0, 0.0])
            for m, w in data:
                mh, ma = mus(m)
                for key, obs, ex in (((m.home_id, "att_home"), m.home_goals, mh), ((m.away_id, "att_away"), m.away_goals, ma),
                                     ((m.home_id, "def_home"), m.away_goals, ma), ((m.away_id, "def_away"), m.home_goals, mh)):
                    acc[key][0] += w * obs
                    acc[key][1] += w * ex
            half = self.team_prior / 2
            self.venue = {k: ((o + half) / (e + half)) ** self.venue_mix for k, (o, e) in acc.items()}
        return self

    def predict(self, league_id, home_id, away_id) -> GoalPrediction | None:
        if league_id not in self.base:  # pas de scores connus pour cette ligue
            return None
        b = self.base.get(league_id, self.g_rate)
        s = self.share.get(league_id, self.g_share)
        bh, ba = b * s, b * (1 - s)
        v = getattr(self, "venue", {}) or {}
        fh = self.att.get(home_id, 1.0) * self.dfn.get(away_id, 1.0) * v.get((home_id, "att_home"), 1.0) * v.get((away_id, "def_away"), 1.0)
        fa = self.att.get(away_id, 1.0) * self.dfn.get(home_id, 1.0) * v.get((away_id, "att_away"), 1.0) * v.get((home_id, "def_home"), 1.0)
        lh = bh * fh ** self.shrink
        la = ba * fa ** self.shrink
        ph, pa = 1 - math.exp(-lh), 1 - math.exp(-la)
        return GoalPrediction(lh, la, ph, pa, self.calibrate_btts(ph * pa),
                              self.calibrate_btts((1 - math.exp(-bh)) * (1 - math.exp(-ba))),
                              1 - _poisson_cdf(2, lh + la))

    def calibrate_btts(self, p: float) -> float:
        if self.btts_a == 0.0 and self.btts_b == 1.0:
            return p
        p = min(max(p, 1e-4), 1 - 1e-4)
        z = self.btts_a + self.btts_b * math.log(p / (1 - p))
        return 1 / (1 + math.exp(-z))


def fit_platt(pairs, iters: int = 50) -> tuple[float, float]:
    """Régression logistique y ~ a + b·logit(p) (méthode de Newton)."""
    a, b = 0.0, 1.0
    xs = [math.log(min(max(p, 1e-4), 1 - 1e-4) / (1 - min(max(p, 1e-4), 1 - 1e-4))) for p, _ in pairs]
    ys = [y for _, y in pairs]
    for _ in range(iters):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            q = 1 / (1 + math.exp(-(a + b * x)))
            ga += q - y
            gb += (q - y) * x
            w = q * (1 - q)
            haa += w
            hab += w * x
            hbb += w * x * x
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a, b = a - da, b - db
        if abs(da) < 1e-8 and abs(db) < 1e-8:
            break
    return a, b
