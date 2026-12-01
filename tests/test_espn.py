from agent.db import connect
from agent.espn import Espn, map_status, penalties_from_summary, referee_from_summary, run_sync_espn
from tests.fake_espn import FakeEspn
from tests.synthetic import make_world

CFG = [{"espn": "aaa.1", "name": "A"}, {"espn": "bbb.1", "name": "B"}, {"espn": "zzz.9", "name": "Inconnue"}]


def test_status_mapping():
    assert map_status({"name": "STATUS_FULL_TIME", "state": "post", "completed": True}) == "FT"
    assert map_status({"name": "STATUS_FINAL_PEN", "state": "post", "completed": True}) == "PEN"
    assert map_status({"name": "STATUS_FINAL_AET", "state": "post", "completed": True}) == "AET"
    assert map_status({"name": "STATUS_SCHEDULED", "state": "pre"}) == "NS"
    assert map_status({"name": "STATUS_POSTPONED", "state": "post", "completed": False}) == "PST"


def test_penalty_parsing_edge_cases():
    summ = {"keyEvents": [
        {"type": {"text": "Penalty - Scored"}, "period": {"number": 2}, "clock": {"displayValue": "90'+3'"}, "team": {"id": "1"}},
        {"type": {"text": "Penalty - Saved"}, "period": {"number": 1}, "clock": {"displayValue": "20'"}, "team": {"id": "2"}},
        {"type": {"text": "Penalty - Scored"}, "period": {"number": 4}, "clock": {"displayValue": "112'"}, "team": {"id": "2"}},
        {"type": {"text": "Penalty - Missed"}, "period": {"number": 5}, "shootout": True, "team": {"id": "1"}},
    ], "header": {"competitions": [{"competitors": [{"score": "1"}, {"score": "1"}], "details": [
        {"type": {"text": "Goal"}, "penaltyKick": True, "scoringPlay": True, "period": {"number": 2},
         "clock": {"displayValue": "90'+3'"}, "team": {"id": "1"}}]}]}}
    assert penalties_from_summary(summ, 1, 2) == (1, 1, True)
    # des buts au score mais aucun détail -> pas de données
    assert penalties_from_summary({"keyEvents": [{"type": {"text": "Kickoff"}}],
                                   "header": {"competitions": [{"competitors": [{"score": "2"}]}]}}, 1, 2)[2] is False
    assert referee_from_summary({"gameInfo": {"officials": [
        {"fullName": "X", "position": {"name": "Assistant Referee"}},
        {"fullName": "Clément Turpin", "position": {"name": "Referee"}}]}}) == "Clément Turpin"


def test_espn_sync_end_to_end(tmp_path):
    matches, _ = make_world(seed=9, n_leagues=2, weeks_current=12)
    fake = FakeEspn(matches, {1: "aaa.1", 2: "bbb.1"})
    conn = connect(str(tmp_path / "e.db"))
    s = run_sync_espn(Espn(session=fake, sleep=lambda x: None, workers=4), conn, CFG)
    assert any("zzz.9" in w for w in s["warnings"])
    truth = {m.fixture_id: (m.home_pens, m.away_pens, m.referee.split(",")[0]) for m in matches}
    rows = conn.execute("SELECT id, home_pens, away_pens, referee, events_state, league_id FROM fixtures "
                        "WHERE status='FT'").fetchall()
    assert len(rows) == len(matches)
    for r in rows:
        assert r["events_state"] == 1
        assert (r["home_pens"], r["away_pens"], r["referee"]) == truth[r["id"]], r["id"]
    upcoming = conn.execute("SELECT COUNT(*) n, SUM(referee IS NOT NULL) r FROM fixtures WHERE status='NS'").fetchone()
    assert upcoming["n"] > 0 and upcoming["r"] == upcoming["n"]
    # 2e passage : les mois terminés et les matchs déjà analysés ne sont pas retéléchargés
    n0 = len(fake.calls)
    s2 = run_sync_espn(Espn(session=fake, sleep=lambda x: None, workers=4), conn, CFG)
    new = fake.calls[n0:]
    assert sum(1 for c in new if c[1] == "summary") == 0
    assert sum(1 for c in new if c[1] == "scoreboard") <= 3 * 10  # seulement les jours récents/à venir
