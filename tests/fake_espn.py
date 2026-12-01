"""Faux serveur ESPN (format scoreboard / summary) pour tester la source gratuite."""
import random
from datetime import datetime, timedelta

from agent.db import iso, now_utc
from tests.fake_api import FakeResponse


class FakeEspn:
    def __init__(self, matches, slugs: dict, n_upcoming=10, seed=0):
        """slugs : {league_id synthétique -> slug ESPN}"""
        self.headers = {}
        self.rng = random.Random(seed)
        self.slugs = slugs
        self.events = {}   # id -> (slug, event json, summary json)
        self.calls = []
        for m in matches:
            self._add_played(m)
        fid = 800_000
        cur = max(m.season for m in matches)
        for L, slug in slugs.items():
            teams = sorted({m.home_id for m in matches if m.league_id == L})[:n_upcoming]
            for i in range(0, len(teams) - 1, 2):
                ko = now_utc() + timedelta(hours=4 + 3 * i)
                ev = self._event(fid, cur, ko.strftime("%Y-%m-%dT%H:%MZ"), teams[i], teams[i + 1],
                                 {"name": "STATUS_SCHEDULED", "state": "pre", "completed": False}, 0, 0)
                summ = {"gameInfo": {"officials": [{"fullName": f"Ref Surname{L}x1",
                                                    "position": {"name": "Referee"}, "order": 1}]}}
                self.events[fid] = (slug, ev, summ)
                fid += 1

    def _event(self, fid, season, date, h, a, stype, hs, as_):
        return {"id": str(fid), "date": date, "season": {"year": season},
                "competitions": [{"competitors": [
                    {"homeAway": "home", "team": {"id": str(h), "displayName": f"Team{h}"}, "score": str(hs)},
                    {"homeAway": "away", "team": {"id": str(a), "displayName": f"Team{a}"}, "score": str(as_)}],
                    "status": {"type": stype}}]}

    def _add_played(self, m):
        slug = self.slugs.get(m.league_id)
        if not slug:
            return
        ko = datetime.fromisoformat(m.kickoff).strftime("%Y-%m-%dT%H:%MZ")
        key, details = [], []
        goals = {m.home_id: 0, m.away_id: 0}
        key.append({"type": {"text": "Kickoff", "type": "kickoff"}, "period": {"number": 1},
                    "clock": {"displayValue": "0'"}})
        for team, n, n_sc in ((m.home_id, m.home_pens, m.home_pen_goals), (m.away_id, m.away_pens, m.away_pen_goals)):
            outcomes = ["Scored"] * n_sc + [self.rng.choice(["Missed", "Saved"]) for _ in range(n - n_sc)]
            minutes = self.rng.sample(range(1, 96), len(outcomes))  # minutes distinctes
            for outcome, minute in zip(outcomes, minutes):
                period = 1 if minute <= 45 else 2
                disp = f"{min(minute, 90)}'" + (f"+{minute-90}'" if minute > 90 else "")
                ev = {"type": {"text": f"Penalty - {outcome}", "type": f"penalty---{outcome.lower()}"},
                      "period": {"number": period}, "clock": {"displayValue": disp},
                      "team": {"id": str(team)}, "scoringPlay": outcome == "Scored"}
                key.append(ev)
                if outcome == "Scored":
                    details.append({"type": {"text": "Goal"}, "penaltyKick": True, "scoringPlay": True,
                                    "period": {"number": period}, "clock": {"displayValue": disp},
                                    "team": {"id": str(team)}})
        goals = {m.home_id: m.home_goals, m.away_id: m.away_goals}
        for team, g, ps in ((m.home_id, m.home_goals, m.home_pen_goals), (m.away_id, m.away_goals, m.away_pen_goals)):
            for _ in range(g - ps):
                key.append({"type": {"text": "Goal", "type": "goal"}, "period": {"number": 2},
                            "clock": {"displayValue": "60'"}, "team": {"id": str(team)}, "scoringPlay": True})
        if m.fixture_id % 5 == 0:  # bruit à ignorer
            key.append({"type": {"text": "Penalty - Scored", "type": "penalty---scored"}, "period": {"number": 3},
                        "clock": {"displayValue": "105'"}, "team": {"id": str(m.away_id)}})
            key.append({"type": {"text": "Penalty - Scored", "type": "penalty---scored"}, "period": {"number": 5},
                        "clock": {"displayValue": "120'"}, "team": {"id": str(m.home_id)}, "shootout": True})
        ev = self._event(m.fixture_id, m.season, ko, m.home_id, m.away_id,
                         {"name": "STATUS_FULL_TIME", "state": "post", "completed": True},
                         goals[m.home_id], goals[m.away_id])
        com, seq = [{"sequence": 0, "text": "First Half begins.", "play": {"period": {"number": 1}}}], 0
        for team, opp, n, n_sc, nb in ((m.home_id, m.away_id, m.home_pens, m.home_pen_goals, m.home_box),
                                       (m.away_id, m.home_id, m.away_pens, m.away_pen_goals, m.away_box)):
            for _ in range(nb or 0):
                seq += 1
                com.append({"sequence": seq, "text": f"Attempt missed. P{team}_9 (Team{team}) right footed shot "
                            "from the centre of the box is close.", "play": {"period": {"number": 1},
                                                                             "team": {"displayName": f"Team{team}"}}})
            for i in range(n):
                seq += 1
                com.append({"sequence": seq, "text": f"Penalty Team{team}. P{team}_{7 + i % 2} draws a foul in the penalty area.",
                            "play": {"period": {"number": 2}}})
                com.append({"sequence": seq + 0.5, "text": f"Penalty conceded by P{opp}_4 (Team{opp}) after a foul in the penalty area.",
                            "play": {"period": {"number": 2}}})
                txt = (f"Goal! Team{m.home_id} 1, Team{m.away_id} 0. P{team}_10 (Team{team}) converts the penalty with a right footed shot."
                       if i < n_sc else f"Penalty saved! Team{m.home_id} 0, Team{m.away_id} 0. P{team}_10 (Team{team}) fails to capitalise on this great opportunity.")
                com.append({"sequence": seq + 0.7, "text": txt, "play": {"period": {"number": 2}}})
        rosters = [{"homeAway": side, "roster": [{"starter": k <= 11, "subbedIn": k == 12,
                                                  "athlete": {"displayName": f"P{tid}_{k}"}} for k in range(1, 15)]}
                   for side, tid in (("home", m.home_id), ("away", m.away_id))]
        summ = {"keyEvents": key, "commentary": com, "rosters": rosters,
                "header": {"competitions": [{"competitors": ev["competitions"][0]["competitors"],
                                             "details": details}]},
                "gameInfo": {"officials": [
                    {"fullName": "Some Assistant", "position": {"name": "Assistant Referee"}, "order": 2},
                    {"fullName": m.referee.split(",")[0], "position": {"name": "Referee"}, "order": 1}]}}
        self.events[m.fixture_id] = (slug, ev, summ)

    def get(self, url, params=None, timeout=None):
        params = params or {}
        path = url.split("/soccer/")[-1]
        slug, ep = path.rsplit("/", 1)
        self.calls.append((slug, ep, dict(params)))
        if slug not in self.slugs.values():
            return FakeResponse({"code": 400, "message": "unknown league"}, {}, status=400)
        if ep == "scoreboard":
            if "dates" in params:
                assert "-" not in params["dates"], "ESPN refuse les plages de dates"
                day = datetime.strptime(params["dates"], "%Y%m%d").strftime("%Y-%m-%d")
            else:
                day = now_utc().strftime("%Y-%m-%d")
            evs = [ev for s, ev, _ in self.events.values() if s == slug and ev["date"][:10] == day]
            cal = sorted({ev["date"][:10] + "T07:00Z" for s, ev, _ in self.events.values() if s == slug})
            return FakeResponse({"leagues": [{"name": f"League {slug}", "season": {"year": 2026},
                                              "calendar": cal}], "events": evs}, {})
        if ep == "summary":
            fid = int(params["event"])
            return FakeResponse(self.events[fid][2], {})
        return FakeResponse({}, {}, status=404)
