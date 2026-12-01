import os

import pytest
import yaml

from agent import main as main_mod
from agent.api import ApiFootball
from agent.collect import count_penalties, run_sync
from agent.db import connect
from tests.fake_api import FakeSession
from tests.synthetic import make_world

NAMES = {1: "Ligue Test A", 2: "Ligue Test B", 3: "Ligue Test C"}
CFG_LEAGUES = [{"api_football": 1, "name": "Ligue Test A"}, {"api_football": 2, "name": "Ligue Test B"},
               {"api_football": 3, "name": "Mauvais nom"}, {"api_football": 99, "name": "Inexistante"}]


def make_api(session):
    return ApiFootball("fake-key", session=session, sleep=lambda s: None, min_interval=0)


def test_count_penalties_rules():
    ev = [
        {"time": {"elapsed": 30, "extra": None}, "team": {"id": 1}, "type": "Goal", "detail": "Penalty"},
        {"time": {"elapsed": 30, "extra": None}, "team": {"id": 1}, "type": "Goal", "detail": "Penalty"},  # doublon / retiré
        {"time": {"elapsed": 90, "extra": 4}, "team": {"id": 2}, "type": "Goal", "detail": "Missed Penalty"},
        {"time": {"elapsed": 105, "extra": None}, "team": {"id": 2}, "type": "Goal", "detail": "Penalty"},  # prolongation
        {"time": {"elapsed": 120, "extra": None}, "team": {"id": 1}, "type": "Goal", "detail": "Penalty",
         "comments": "Penalty Shootout"},
        {"time": {"elapsed": 50, "extra": None}, "team": {"id": 2}, "type": "Var", "detail": "Penalty cancelled"},
        {"time": {"elapsed": 60, "extra": None}, "team": {"id": 1}, "type": "Goal", "detail": "Normal Goal"},
    ]
    assert count_penalties(ev, 1, 2) == (1, 1)


def test_sync_counts_and_quota_resume(tmp_path):
    matches, _ = make_world(seed=2, weeks_current=12)
    truth = {m.fixture_id: (m.home_pens, m.away_pens, m.home_pen_goals, m.away_pen_goals,
                            m.home_goals, m.away_goals) for m in matches}
    no_ev = {matches[5].fixture_id, matches[-3].fixture_id}
    fake = FakeSession(matches, NAMES, daily_limit=25, no_events_ids=no_ev)
    conn = connect(str(tmp_path / "db.sqlite"))

    s1 = run_sync(make_api(fake), conn, CFG_LEAGUES)
    assert s1["quota_hit"] and s1["events_pending"] > 0
    assert any("99" in w for w in s1["warnings"])          # ligue inexistante signalée
    assert any("Mauvais nom" in w for w in s1["warnings"])  # nom incohérent signalé

    # nouveau jour : quota remis à zéro, la collecte reprend où elle s'était arrêtée
    for _ in range(10):
        fake.daily_limit += 10_000
        s = run_sync(make_api(fake), conn, CFG_LEAGUES)
        if not s["quota_hit"] and s["events_pending"] == 0:
            break
    assert s["events_pending"] == 0

    rows = conn.execute("SELECT * FROM fixtures WHERE status='FT'").fetchall()
    assert len(rows) == len(matches)
    for r in rows:
        if r["id"] in no_ev:
            assert r["events_state"] == 2
        else:
            got = (r["home_pens"], r["away_pens"], r["home_pen_goals"], r["away_pen_goals"],
                   r["home_goals"], r["away_goals"])
            assert r["events_state"] == 1 and got == truth[r["id"]], (got, truth[r["id"]])

    # saison précédente terminée -> plus jamais re-téléchargée
    before = len(fake.log)
    run_sync(make_api(fake), conn, CFG_LEAGUES)
    new_calls = fake.log[before:]
    assert not any(p.get("season") == 2025 for _, p in new_calls)


def test_full_run_end_to_end(tmp_path, monkeypatch, capsys):
    matches, _ = make_world(seed=4, weeks_current=14)
    fake = FakeSession(matches, NAMES)
    cfg = yaml.safe_load(open(os.path.join(main_mod.ROOT, "config.yaml"), encoding="utf-8"))
    cfg["leagues"] = CFG_LEAGUES
    cfg["source"] = "api-football"
    cfg["min_probability"] = 0.30
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("PENALTY_CONFIG", str(cfg_path))
    monkeypatch.setenv("PENALTY_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("PENALTY_REPORTS", str(tmp_path / "reports"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setattr(main_mod, "make_api", lambda cfg: make_api(fake))
    sent = []
    monkeypatch.setattr(main_mod, "broadcast", lambda text, subscribers=True: sent.append(text))

    assert main_mod.main(["run"]) == 0
    text = sent[-1]
    assert "Agent Penalty" in text and "cote juste" in text
    assert "Team" in text
    files = os.listdir(tmp_path / "reports")
    assert "latest.md" in files and any(f.startswith("predictions-") for f in files)

    # backtest + auto-réglage, puis un run qui utilise les réglages trouvés
    assert main_mod.main(["backtest", "--tune", "--days", "60"]) == 0
    assert "Backtest" in sent[-1]
    assert os.path.exists(tmp_path / "data" / "params-apifootball.json")
    assert main_mod.main(["run", "--no-sync"]) == 0
    print("\n===== MESSAGE TELEGRAM =====\n" + sent[-1])
    print("\n===== BACKTEST =====\n" + sent[-2])
