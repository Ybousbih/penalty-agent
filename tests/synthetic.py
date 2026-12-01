"""Générateur de championnats simulés avec des « vrais » facteurs connus."""
import math
import random
from datetime import datetime, timedelta, timezone

from agent.model import Match


def poisson(rng, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= L:
            return k
        k += 1


def make_world(seed=1, n_leagues=3, n_teams=20, n_refs=16, sigma_team=0.4, sigma_ref=0.35,
               seasons=(2025, 2026), weeks_current=15):
    rng = random.Random(seed)
    truth = {"att": {}, "def": {}, "ref": {}, "base": {}}
    matches = []
    fid = 1
    for L in range(1, n_leagues + 1):
        base = [0.26, 0.34, 0.30, 0.22][(L - 1) % 4]
        truth["base"][L] = base
        teams = [L * 1000 + t for t in range(n_teams)]
        refs = [f"Ref Surname{L}x{r}, Country" for r in range(n_refs)]
        for t in teams:
            truth["att"][t] = math.exp(rng.gauss(0, sigma_team) - sigma_team**2 / 2)
            truth["def"][t] = math.exp(rng.gauss(0, sigma_team) - sigma_team**2 / 2)
            truth.setdefault("gatt", {})[t] = math.exp(rng.gauss(0, 0.3))
            truth.setdefault("gdef", {})[t] = math.exp(rng.gauss(0, 0.3))
            truth.setdefault("conv", {})[t] = min(0.95, max(0.5, rng.gauss(0.78, 0.08)))
        for r in refs:
            truth["ref"][r] = math.exp(rng.gauss(0, sigma_ref) - sigma_ref**2 / 2)
        for season in seasons:
            start = datetime(season, 8, 10, 15, tzinfo=timezone.utc)
            rounds = [(h, a) for h in teams for a in teams if h != a]
            rng.shuffle(rounds)
            per_week = n_teams // 2
            n_weeks = len(rounds) // per_week
            if season == seasons[-1]:
                n_weeks = weeks_current
            for wk in range(n_weeks):
                for h, a in rounds[wk * per_week:(wk + 1) * per_week]:
                    ref = rng.choice(refs)
                    r = truth["ref"][ref]
                    mu_h = base * 0.57 * truth["att"][h] * truth["def"][a] * r
                    mu_a = base * 0.43 * truth["att"][a] * truth["def"][h] * r
                    ko = start + timedelta(days=7 * wk, hours=rng.randint(0, 50))
                    hp, ap = poisson(rng, mu_h), poisson(rng, mu_a)
                    hs = sum(rng.random() < truth["conv"][h] for _ in range(hp))
                    as_ = sum(rng.random() < truth["conv"][a] for _ in range(ap))
                    hg = hs + poisson(rng, 1.45 * truth["gatt"][h] * truth["gdef"][a])
                    ag = as_ + poisson(rng, 1.15 * truth["gatt"][a] * truth["gdef"][h])
                    hb = poisson(rng, 6 * truth["att"][h] ** 0.8 * truth["def"][a] ** 0.8)
                    ab = poisson(rng, 5 * truth["att"][a] ** 0.8 * truth["def"][h] ** 0.8)
                    matches.append(Match(fid, L, season, ko.isoformat(), h, a, ref, hp, ap, hs, as_, hg, ag, hb, ab))
                    fid += 1
    return matches, truth
