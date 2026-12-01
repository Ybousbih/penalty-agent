from datetime import datetime, timezone

from agent.experiment import format_markdown, run_goals, run_penalty
from agent.model import PenaltyModel
from tests.synthetic import make_world


def test_defaults_reproduce_previous_model():
    matches, _ = make_world(seed=5)
    a = PenaltyModel().fit(matches)
    b = PenaltyModel(half_life_days=None, continuity_eta=0, venue_mix=0, month_tau=0,
                     dominance_beta=0, xg_gamma=0).fit(matches)
    x = matches[-1]
    assert abs(a.predict(1, x.home_id, x.away_id, x.referee).prob -
               b.predict(1, x.home_id, x.away_id, x.referee).prob) < 1e-12


def test_all_coefficients_run_and_experiment_report():
    matches, _ = make_world(seed=5, n_leagues=2)
    m = PenaltyModel(half_life_days=180, venue_mix=0.5, month_tau=30, dominance_beta=0.5).fit(matches)
    x = matches[-1]
    p = m.predict(x.league_id, x.home_id, x.away_id, x.referee, kickoff=x.kickoff)
    assert 0 < p.prob < 1
    until = datetime(2026, 11, 1, tzinfo=timezone.utc)
    stages = [("Version actuelle", {}), ("+ ancienneté", {"half_life_days": [None, 180.0]}),
              ("+ écart de niveau", {"dominance_beta": [0.0, 0.5]})]
    pen = run_penalty(matches, {"team_prior": 25}, None, datetime(2026, 10, 15, tzinfo=timezone.utc), until,
                      tune_days=42, stages=stages, log=lambda *a: None)
    goals = run_goals(matches, {}, datetime(2026, 10, 15, tzinfo=timezone.utc), until, tune_days=42,
                      stages=[("Version actuelle", {}), ("+ domicile / extérieur", {"venue_mix": [0.0, 0.5]})],
                      log=lambda *a: None)
    md = format_markdown(pen, goals, "test")
    assert "Penalty dans le match" in md and "écart de niveau" in md
