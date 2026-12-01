"""Modèle de probabilité « au moins un penalty dans le match ».

Nombre de penalties obtenus par chaque équipe ~ Poisson :

  λ_dom = taux_ligue × part_dom × obtient(dom) × concède(ext) × arbitre
  λ_ext = taux_ligue × (1-part_dom) × obtient(ext) × concède(dom) × arbitre
  P(≥1 penalty) = 1 - exp(-(λ_dom + λ_ext))

Chaque facteur vaut 1 en moyenne. Il est estimé sur la saison en cours
(poids 1) et la saison précédente (poids `prev_season_weight`), avec un
« lissage bayésien » : une équipe ou un arbitre avec peu de matchs reste
proche de 1, pour ne pas sur-réagir à 2-3 penalties isolés.
Les facteurs sont ajustés en tenant compte des adversaires et des arbitres
rencontrés (quelques itérations successives).
"""
from __future__ import annotations

import math
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Match:
    fixture_id: int
    league_id: int
    season: int
    kickoff: str
    home_id: int
    away_id: int
    referee: str | None
    home_pens: int
    away_pens: int
    home_pen_goals: int | None = None   # penalties réussis
    away_pen_goals: int | None = None
    home_goals: int | None = None       # score final
    away_goals: int | None = None
    home_box: int | None = None         # tirs dans la surface adverse
    away_box: int | None = None


@dataclass
class Prediction:
    prob: float               # P(au moins 1 penalty)
    lam: float                # nombre moyen de penalties attendu
    prob_home: float          # P(penalty pour l'équipe à domicile)
    prob_away: float
    prob_league: float        # P moyenne dans cette ligue
    referee_known: bool
    factors: dict = field(default_factory=dict)
    low_data: bool = False
    prob_home_pen_goal: float = 0.0   # P(l'équipe à domicile marque sur penalty)
    prob_away_pen_goal: float = 0.0
    prob_any_pen_goal: float = 0.0    # P(au moins un penalty marqué)
    conv_home: float = 0.0            # taux de réussite estimé des tireurs
    conv_away: float = 0.0

    @property
    def fair_odds(self) -> float:
        return 1.0 / self.prob if self.prob > 0 else float("inf")

    @property
    def lift(self) -> float:
        return self.prob / self.prob_league if self.prob_league else 1.0


def referee_key(name: str | None) -> str | None:
    """« Clément Turpin, France » et « C. Turpin » -> « c turpin »."""
    if not name:
        return None
    name = name.split(",")[0]
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    toks = name.replace(".", " ").replace("-", " ").lower().split()
    if not toks:
        return None
    if len(toks) == 1:
        return toks[0]
    return toks[0][0] + " " + " ".join(toks[1:])


class PenaltyModel:
    def __init__(
        self,
        prev_season_weight: float = 0.6,
        team_prior: float = 3.0,        # « penalties attendus » fictifs ajoutés pour lisser
        referee_prior: float = 4.0,
        league_prior_matches: float = 80.0,
        home_share_prior: float = 20.0,
        iterations: int = 5,
        min_factor: float = 0.35,
        max_factor: float = 3.0,
        shrink: float = 1.0,            # <1 : rapproche les probas de la moyenne (anti-excès de confiance)
        conversion_prior: float = 15.0,  # penalties fictifs pour lisser le taux de réussite d'une équipe
        box_gamma: float = 0.0,          # poids de la présence dans la surface (tirs dans la surface)
        player_kappa: float = 0.0,       # poids de l'absence des joueurs qui obtiennent / concèdent
        taker_prior: float = 8.0,        # lissage du taux de réussite d'un tireur
    ):
        self.prev_w = prev_season_weight
        self.team_prior = team_prior
        self.referee_prior = referee_prior
        self.league_prior = league_prior_matches
        self.share_prior = home_share_prior
        self.iterations = iterations
        self.min_f, self.max_f = min_factor, max_factor
        self.shrink = shrink
        self.conv_prior = conversion_prior
        self.box_gamma, self.player_kappa, self.taker_prior = box_gamma, player_kappa, taker_prior
        self.players = None
        self.fitted = False

    # ------------------------------------------------------------------ fit
    def _weights(self, matches):
        cur = {}
        for m in matches:
            if m.season > cur.get(m.league_id, -1):
                cur[m.league_id] = m.season
        out = []
        for m in matches:
            c = cur[m.league_id]
            out.append(1.0 if m.season == c else (self.prev_w if m.season == c - 1 else 0.0))
        return out

    def _clamp(self, x):
        return min(self.max_f, max(self.min_f, x))

    def _box_priors(self, data):
        """Présence dans la surface : tirs dans la surface pour / contre, rapportés à la moyenne
        de la ligue du match. Sert de point de départ (a priori) aux facteurs penalty."""
        lb, ln = defaultdict(float), defaultdict(float)
        for m, wi in data:
            if m.home_box is not None and m.away_box is not None:
                lb[m.league_id] += wi * (m.home_box + m.away_box) / 2
                ln[m.league_id] += wi
        lavg = {L: lb[L] / ln[L] for L in lb if ln[L] > 0 and lb[L] > 0}
        bf, bfe, ba, bae = defaultdict(float), defaultdict(float), defaultdict(float), defaultdict(float)
        for m, wi in data:
            if m.home_box is None or m.away_box is None or m.league_id not in lavg:
                continue
            avg = lavg[m.league_id]
            bf[m.home_id] += wi * m.home_box; bfe[m.home_id] += wi * avg
            bf[m.away_id] += wi * m.away_box; bfe[m.away_id] += wi * avg
            ba[m.home_id] += wi * m.away_box; bae[m.home_id] += wi * avg
            ba[m.away_id] += wi * m.home_box; bae[m.away_id] += wi * avg
        k = 3 * (sum(lavg.values()) / len(lavg)) if lavg else 1.0  # ~3 matchs fictifs
        g = self.box_gamma
        self.box_att = {t: ((bf[t] + k) / (bfe[t] + k)) ** g for t in bfe}
        self.box_def = {t: ((ba[t] + k) / (bae[t] + k)) ** g for t in bae}

    def fit(self, matches: list[Match], players=None) -> "PenaltyModel":
        w = self._weights(matches)
        data = [(m, wi) for m, wi in zip(matches, w) if wi > 0]
        self.box_att, self.box_def = {}, {}
        if self.box_gamma:
            self._box_priors(data)
        self.n_matches = len(data)
        tot_w = sum(wi for _, wi in data) or 1.0
        tot_p = sum(wi * (m.home_pens + m.away_pens) for m, wi in data)
        tot_h = sum(wi * m.home_pens for m, wi in data)
        self.g_rate = tot_p / tot_w if tot_w else 0.3
        self.g_share = tot_h / tot_p if tot_p else 0.55

        lw, lp, lh = defaultdict(float), defaultdict(float), defaultdict(float)
        for m, wi in data:
            lw[m.league_id] += wi
            lp[m.league_id] += wi * (m.home_pens + m.away_pens)
            lh[m.league_id] += wi * m.home_pens
        self.base = {
            L: (lp[L] + self.league_prior * self.g_rate) / (lw[L] + self.league_prior) for L in lw
        }
        self.share = {
            L: (lh[L] + self.share_prior * self.g_share) / (lp[L] + self.share_prior) for L in lw
        }
        self.league_matches = dict(lw)

        att, dfn, ref = {}, {}, {}
        rkeys = [referee_key(m.referee) for m, _ in data]

        def mus(m, rk):
            b, s = self.base[m.league_id], self.share[m.league_id]
            r = ref.get(rk, 1.0) if rk else 1.0
            mu_h = b * s * att.get(m.home_id, 1.0) * dfn.get(m.away_id, 1.0) * r
            mu_a = b * (1 - s) * att.get(m.away_id, 1.0) * dfn.get(m.home_id, 1.0) * r
            return mu_h, mu_a

        for _ in range(self.iterations):
            # 1) capacité à obtenir des penalties
            A, E = defaultdict(float), defaultdict(float)
            for (m, wi), rk in zip(data, rkeys):
                mu_h, mu_a = mus(m, rk)
                A[m.home_id] += wi * m.home_pens
                E[m.home_id] += wi * mu_h / att.get(m.home_id, 1.0)
                A[m.away_id] += wi * m.away_pens
                E[m.away_id] += wi * mu_a / att.get(m.away_id, 1.0)
            att = {t: self._clamp((A[t] + self.team_prior * self.box_att.get(t, 1.0)) / (E[t] + self.team_prior))
                   for t in E}
            # 2) tendance à concéder des penalties
            C, E = defaultdict(float), defaultdict(float)
            for (m, wi), rk in zip(data, rkeys):
                mu_h, mu_a = mus(m, rk)
                C[m.away_id] += wi * m.home_pens
                E[m.away_id] += wi * mu_h / dfn.get(m.away_id, 1.0)
                C[m.home_id] += wi * m.away_pens
                E[m.home_id] += wi * mu_a / dfn.get(m.home_id, 1.0)
            dfn = {t: self._clamp((C[t] + self.team_prior * self.box_def.get(t, 1.0)) / (E[t] + self.team_prior))
                   for t in E}
            # 3) arbitre
            R, E = defaultdict(float), defaultdict(float)
            for (m, wi), rk in zip(data, rkeys):
                if not rk:
                    continue
                mu_h, mu_a = mus(m, rk)
                R[rk] += wi * (m.home_pens + m.away_pens)
                E[rk] += wi * (mu_h + mu_a) / ref.get(rk, 1.0)
            ref = {k: self._clamp((R[k] + self.referee_prior) / (E[k] + self.referee_prior)) for k in E}

        # recalage : le total prédit par ligue doit coller au total observé
        pred = defaultdict(float)
        for (m, wi), rk in zip(data, rkeys):
            mu_h, mu_a = mus(m, rk)
            pred[m.league_id] += wi * (mu_h + mu_a)
        tau = 3.0
        for L in self.base:
            obs = self.base[L] * lw[L]  # total « lissé » visé
            self.base[L] *= (obs + tau) / (pred[L] + tau)

        self.att, self.dfn, self.ref = att, dfn, ref
        # taux de réussite des penalties (par équipe, lissé vers la moyenne)
        tot_a = tot_s = 0.0
        sa, ss = defaultdict(float), defaultdict(float)
        for m, wi in data:
            for team, a, sc in ((m.home_id, m.home_pens, m.home_pen_goals), (m.away_id, m.away_pens, m.away_pen_goals)):
                if sc is None or not a:
                    continue
                sa[team] += wi * a
                ss[team] += wi * sc
                tot_a += wi * a
                tot_s += wi * sc
        self.conv_global = (tot_s / tot_a) if tot_a else 0.78
        self.conv = {t: (ss[t] + self.conv_prior * self.conv_global) / (sa[t] + self.conv_prior) for t in sa}
        # joueurs : qui obtient / concède les penalties de chaque équipe, et les tireurs
        self.drawn_by, self.conceded_by = defaultdict(lambda: defaultdict(float)), defaultdict(lambda: defaultdict(float))
        self.taker_stats = defaultdict(lambda: [0.0, 0.0])            # joueur -> [tirés, marqués]
        self.team_takers = defaultdict(lambda: defaultdict(float))     # équipe -> joueur -> tirs
        self.players = players
        if players is not None:
            for m, wi in data:
                for ev in players.events.get(m.fixture_id, ()):
                    side, winner, conceder, taker, scored = ev
                    team = m.home_id if side == "home" else m.away_id
                    opp = m.away_id if side == "home" else m.home_id
                    if winner:
                        self.drawn_by[team][winner] += wi
                    if conceder:
                        self.conceded_by[opp][conceder] += wi
                    if taker and scored is not None:
                        self.taker_stats[taker][0] += wi
                        self.taker_stats[taker][1] += wi * scored
                        self.team_takers[team][taker] += wi
        # stats brutes pour les explications
        self.team_n = defaultdict(float)
        self.ref_stats = defaultdict(lambda: [0, 0])  # matchs, penalties (saisons en cours + préc.)
        for (m, wi), rk in zip(data, rkeys):
            self.team_n[m.home_id] += wi
            self.team_n[m.away_id] += wi
            if rk:
                self.ref_stats[rk][0] += 1
                self.ref_stats[rk][1] += m.home_pens + m.away_pens
        self.fitted = True
        return self

    # -------------------------------------------------------------- predict
    def league_prob(self, league_id: int) -> float:
        return 1 - math.exp(-self.base.get(league_id, self.g_rate))

    def _absent_share(self, table, team, present) -> float:
        """Part des penalties (obtenus ou concédés) de l'équipe due à des joueurs absents."""
        hist = table.get(team) if table is not None else None
        if not hist or present is None:
            return 0.0
        tot = sum(hist.values())
        return sum(v for p, v in hist.items() if p not in present) / tot if tot else 0.0

    def main_taker(self, team, present=None):
        """Tireur habituel encore présent : (nom, tirés, marqués) ou None."""
        cands = self.team_takers.get(team) if hasattr(self, "team_takers") else None
        if not cands:
            return None
        for name, _ in sorted(cands.items(), key=lambda kv: kv[1], reverse=True):
            if present is None or name in present:
                a, sc = self.taker_stats[name]
                return name, a, sc
        return None

    def top_player(self, table, team, present=None):
        hist = table.get(team) if table is not None else None
        if not hist:
            return None
        for name, v in sorted(hist.items(), key=lambda kv: kv[1], reverse=True):
            if present is None or name in present:
                return name, v
        return None

    def predict(self, league_id: int, home_id: int, away_id: int, referee: str | None,
                present_home=None, present_away=None) -> Prediction:
        b = self.base.get(league_id, self.g_rate)
        s = self.share.get(league_id, self.g_share)
        rk = referee_key(referee)
        r = self.ref.get(rk, 1.0) if rk else 1.0
        ah, aa = self.att.get(home_id, 1.0), self.att.get(away_id, 1.0)
        dh, da = self.dfn.get(home_id, 1.0), self.dfn.get(away_id, 1.0)
        if self.player_kappa and self.players is not None:
            k = self.player_kappa
            ah *= max(0.5, 1 - k * self._absent_share(self.drawn_by, home_id, present_home))
            aa *= max(0.5, 1 - k * self._absent_share(self.drawn_by, away_id, present_away))
            dh *= max(0.5, 1 - k * self._absent_share(self.conceded_by, home_id, present_home))
            da *= max(0.5, 1 - k * self._absent_share(self.conceded_by, away_id, present_away))
        mu_h = b * s * ah * da * r
        mu_a = b * (1 - s) * aa * dh * r
        if self.shrink != 1.0 and b > 0:
            adj = ((mu_h + mu_a) / b) ** (self.shrink - 1.0)
            mu_h, mu_a = mu_h * adj, mu_a * adj
        lam = mu_h + mu_a
        rs = self.ref_stats.get(rk) if rk else None
        ch = self.conv.get(home_id, self.conv_global)
        ca = self.conv.get(away_id, self.conv_global)
        if self.players is not None:  # tireur habituel présent : son propre taux de réussite
            for side, team, present in (("h", home_id, present_home), ("a", away_id, present_away)):
                mt = self.main_taker(team, present)
                if mt:
                    c = (mt[2] + self.taker_prior * self.conv_global) / (mt[1] + self.taker_prior)
                    if side == "h":
                        ch = c
                    else:
                        ca = c
        return Prediction(
            prob_home_pen_goal=1 - math.exp(-mu_h * ch),
            prob_away_pen_goal=1 - math.exp(-mu_a * ca),
            prob_any_pen_goal=1 - math.exp(-(mu_h * ch + mu_a * ca)),
            conv_home=ch, conv_away=ca,
            prob=1 - math.exp(-lam),
            lam=lam,
            prob_home=1 - math.exp(-mu_h),
            prob_away=1 - math.exp(-mu_a),
            prob_league=1 - math.exp(-b),
            referee_known=bool(rk),
            factors={
                "referee": r, "referee_matches": rs[0] if rs else 0,
                "referee_pens": rs[1] if rs else 0,
                "home_wins": ah, "away_wins": aa,
                "home_concedes": dh, "away_concedes": da,
            },
            low_data=min(self.team_n.get(home_id, 0), self.team_n.get(away_id, 0)) < 8,
        )

    def predict_league_only(self, league_id: int) -> float:
        return self.league_prob(league_id)
