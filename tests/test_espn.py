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
    assert penalties_from_summary(summ, 1, 2) == (1, 1, 1, 0, True)  # dom marqué, ext arrêté
    # des buts au score mais aucun détail -> pas de données
    assert penalties_from_summary({"keyEvents": [{"type": {"text": "Kickoff"}}],
                                   "header": {"competitions": [{"competitors": [{"score": "2"}]}]}}, 1, 2)[4] is False
    assert referee_from_summary({"gameInfo": {"officials": [
        {"fullName": "X", "position": {"name": "Assistant Referee"}},
        {"fullName": "Clément Turpin", "position": {"name": "Referee"}}]}}) == "Clément Turpin"


def test_espn_sync_end_to_end(tmp_path):
    matches, _ = make_world(seed=9, n_leagues=2, weeks_current=12)
    fake = FakeEspn(matches, {1: "aaa.1", 2: "bbb.1"})
    conn = connect(str(tmp_path / "e.db"))
    s = run_sync_espn(Espn(session=fake, sleep=lambda x: None, workers=4), conn, CFG)
    assert any("zzz.9" in w for w in s["warnings"])
    truth = {m.fixture_id: (m.home_pens, m.away_pens, m.home_pen_goals, m.away_pen_goals,
                            m.home_goals, m.away_goals, m.referee.split(",")[0]) for m in matches}
    rows = conn.execute("SELECT * FROM fixtures WHERE status='FT'").fetchall()
    assert len(rows) == len(matches)
    for r in rows:
        assert r["events_state"] == 1
        got = (r["home_pens"], r["away_pens"], r["home_pen_goals"], r["away_pen_goals"],
               r["home_goals"], r["away_goals"], r["referee"])
        assert got == truth[r["id"]], (r["id"], got, truth[r["id"]])
    # commentaire : tirs dans la surface, penalties détaillés, compositions
    truth_box = {m.fixture_id: (m.home_box, m.away_box) for m in matches}
    for r in conn.execute("SELECT fixture_id, side, box_shots FROM match_stats").fetchall():
        assert r["box_shots"] == truth_box[r["fixture_id"]][0 if r["side"] == "home" else 1]
    n_pen = conn.execute("SELECT COUNT(*) n, SUM(scored) s FROM pen_events WHERE taker IS NOT NULL").fetchone()
    assert n_pen["n"] == sum(m.home_pens + m.away_pens for m in matches)
    assert n_pen["s"] == sum(m.home_pen_goals + m.away_pen_goals for m in matches)
    assert conn.execute("SELECT COUNT(*) FROM appearances").fetchone()[0] == 12 * 2 * len(matches)
    from agent.players import PlayerData
    pdata = PlayerData.load(conn, ["aaa.1", "bbb.1"])
    t = matches[-1].home_id
    pres = pdata.presence(t, "2099-01-01T00:00:00+00:00")
    assert f"p{t} 10" in pres and f"p{t} 13" not in pres
    upcoming = conn.execute("SELECT COUNT(*) n FROM fixtures WHERE status='NS'").fetchone()
    assert upcoming["n"] > 0
    # 2e passage : les mois terminés et les matchs déjà analysés ne sont pas retéléchargés
    n0 = len(fake.calls)
    s2 = run_sync_espn(Espn(session=fake, sleep=lambda x: None, workers=4), conn, CFG)
    new = fake.calls[n0:]
    assert sum(1 for c in new if c[1] == "summary") == 0
    assert sum(1 for c in new if c[1] == "scoreboard") <= 3 * 10  # seulement les jours récents/à venir


# ---------------------------------------------------------------- football-data
from agent.footballdata import FootballData, enrich_referees, similarity  # noqa: E402
from tests.fake_api import FakeResponse  # noqa: E402


def test_team_name_similarity():
    assert similarity("Paris Saint-Germain", "Paris Saint-Germain FC") > 0.8
    assert similarity("Stade Rennais", "Stade Rennais FC 1901") > 0.6
    assert similarity("Marseille", "Olympique de Marseille") > 0.6
    assert similarity("Internazionale", "FC Internazionale Milano") > 0.6
    assert similarity("Marseille", "Paris Saint-Germain FC") < 0.4


class FakeFD:
    def __init__(self, conn, slug):
        self.headers = {}
        rows = conn.execute("SELECT id, kickoff, home_name, away_name, status FROM fixtures WHERE league_id=?",
                            (slug,)).fetchall()
        self.truth = {}
        self.matches = []
        for r in rows:
            ref = f"Referee {r['id'] % 13}"
            self.truth[r["id"]] = ref
            self.matches.append({"utcDate": r["kickoff"].replace("+00:00", "Z"),
                                 "status": "FINISHED" if r["status"] == "FT" else "TIMED",
                                 "homeTeam": {"name": r["home_name"] + " FC"},
                                 "awayTeam": {"name": "AS " + r["away_name"]},
                                 "season": {}, "referees": [{"name": ref, "type": "REFEREE"},
                                                            {"name": "VAR guy", "type": "VIDEO_ASSISTANT_REFEREE_N1"}]})

    def get(self, url, params=None, timeout=None):
        return FakeResponse({"matches": self.matches}, {})


def test_football_data_referees(tmp_path):
    matches, _ = make_world(seed=9, n_leagues=1, weeks_current=6)
    fake = FakeEspn(matches, {1: "fra.1"})
    conn = connect(str(tmp_path / "e.db"))
    run_sync_espn(Espn(session=fake, sleep=lambda x: None, workers=4), conn, [{"espn": "fra.1"}])
    fd_fake = FakeFD(conn, "fra.1")
    stats = enrich_referees(FootballData("k", session=fd_fake, sleep=lambda x: None, min_interval=0), conn, ["fra.1"])
    assert stats["matched"] > 0
    rows = conn.execute("SELECT id, referee FROM fixtures WHERE league_id='fra.1'").fetchall()
    good = sum(1 for r in rows if r["referee"] == fd_fake.truth[r["id"]])
    assert good / len(rows) > 0.97, good / len(rows)
