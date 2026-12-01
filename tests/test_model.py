import math

from agent.backtest import walk_forward
from agent.model import PenaltyModel, referee_key
from tests.synthetic import make_world


def corr(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return sxy / (sx * sy)


def test_referee_key():
    assert referee_key("Clément Turpin, France") == "c turpin"
    assert referee_key("C. Turpin") == "c turpin"
    assert referee_key("J. Gil Manzano, Spain") == referee_key("Jesús Gil Manzano")
    assert referee_key(None) is None and referee_key("") is None


def test_recovers_true_factors():
    matches, truth = make_world(seed=3)
    m = PenaltyModel().fit(matches)
    teams = list(truth["att"])
    c_att = corr([truth["att"][t] for t in teams], [m.att.get(t, 1) for t in teams])
    c_def = corr([truth["def"][t] for t in teams], [m.dfn.get(t, 1) for t in teams])
    refs = list(truth["ref"])
    from agent.model import referee_key as rk
    c_ref = corr([truth["ref"][r] for r in refs], [m.ref.get(rk(r), 1) for r in refs])
    print(f"corr att={c_att:.2f} def={c_def:.2f} ref={c_ref:.2f}")
    assert c_att > 0.5 and c_def > 0.5 and c_ref > 0.4
    # le λ moyen prédit par ligue colle au taux observé (±10 %)
    from collections import defaultdict
    n, obs, pred = defaultdict(int), defaultdict(int), defaultdict(float)
    for x in matches:
        n[x.league_id] += 1
        obs[x.league_id] += x.home_pens + x.away_pens
        pred[x.league_id] += m.predict(x.league_id, x.home_id, x.away_id, x.referee).lam
    for L in n:
        assert abs(pred[L] / obs[L] - 1) < 0.10, (L, pred[L], obs[L])


def test_probabilities_sane():
    matches, _ = make_world(seed=5)
    m = PenaltyModel().fit(matches)
    x = matches[-1]
    p = m.predict(x.league_id, x.home_id, x.away_id, x.referee)
    assert 0 < p.prob < 1 and p.fair_odds > 1
    unknown = m.predict(x.league_id, 999999, 888888, None)
    assert abs(unknown.prob - m.league_prob(x.league_id)) < 0.03


def test_backtest_beats_league_average():
    matches, _ = make_world(seed=7)
    res = walk_forward(matches, step_days=14)
    print({k: res[k] for k in ("n", "skill", "brier_model", "brier_league")})
    assert res["ok"] and res["skill"] > 0


def test_conversion_and_goal_model():
    from agent.goals import GoalModel
    matches, truth = make_world(seed=21)
    m = PenaltyModel().fit(matches)
    assert 0.7 < m.conv_global < 0.86
    x = matches[-1]
    p = m.predict(x.league_id, x.home_id, x.away_id, x.referee)
    assert 0 < p.prob_home_pen_goal < 1 - (1 - p.prob) * 0 and p.prob_any_pen_goal <= p.prob + 1e-9
    gm = GoalModel().fit(matches)
    teams = list(truth["gatt"])
    c = corr([truth["gatt"][t] for t in teams], [gm.att.get(t, 1) for t in teams])
    print(f"corr attaque buts = {c:.2f}")
    assert c > 0.6
    g = gm.predict(x.league_id, x.home_id, x.away_id)
    assert abs(g.prob_btts - g.prob_home_scores * g.prob_away_scores) < 1e-9


def test_backtest_new_markets():
    matches, _ = make_world(seed=7)
    res = walk_forward(matches, step_days=14)
    ex = res["extra"]
    print({k: round(v["skill"], 3) for k, v in ex.items()})
    assert set(ex) == {"team_pen_goal", "team_scores", "btts"}
    assert ex["btts"]["skill"] > 0 and ex["team_scores"]["skill"] > 0


def test_platt_recalibration():
    import random
    from agent.goals import GoalModel, fit_platt
    rng = random.Random(1)
    pairs = []
    for _ in range(4000):  # modèle trop sûr de lui : vraie proba = 0.5 + 0.5*(p-0.5)
        p = rng.uniform(0.3, 0.8)
        pairs.append((p, int(rng.random() < 0.5 + 0.5 * (p - 0.5))))
    a, b = fit_platt(pairs)
    assert 0.3 < b < 0.75
    gm = GoalModel(btts_a=a, btts_b=b)
    assert abs(gm.calibrate_btts(0.75) - 0.625) < 0.04


def test_box_presence_improves_synthetic():
    matches, _ = make_world(seed=7)
    r0 = walk_forward(matches, {"team_prior": 25}, step_days=14)
    r1 = walk_forward(matches, {"team_prior": 25, "box_gamma": 1.0}, step_days=14)
    print("skill sans surface", round(r0["skill"], 4), "avec surface", round(r1["skill"], 4))
    assert r1["skill"] > r0["skill"]
