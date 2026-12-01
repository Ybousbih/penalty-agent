"""Faux serveur API-Football (même format JSON que la vraie API) pour tester
toute la chaîne sans réseau ni clé."""
import random
from datetime import timedelta

from agent.db import now_utc, iso


class FakeResponse:
    def __init__(self, payload, headers, status=200):
        self._p, self.headers, self.status_code = payload, headers, status
        self.text = str(payload)[:200]

    def json(self):
        return self._p

    def raise_for_status(self):
        pass


class FakeSession:
    def __init__(self, world_matches, league_names, daily_limit=10_000, n_upcoming=12, seed=0,
                 no_events_ids=()):
        self.headers = {}
        self.rng = random.Random(seed)
        self.daily_limit, self.used = daily_limit, 0
        self.league_names = league_names
        self.log = []
        self.fixtures = {}
        self.no_events_ids = set(no_events_ids)
        for m in world_matches:
            self.fixtures[m.fixture_id] = self._played(m)
        # matchs à venir (dans les prochaines heures)
        fid = 900_000
        by_league = {}
        for m in world_matches:
            by_league.setdefault(m.league_id, set()).update([m.home_id, m.away_id])
        cur_season = max(m.season for m in world_matches)
        for L, teams in by_league.items():
            teams = sorted(teams)
            self.rng.shuffle(teams)
            for i in range(0, min(len(teams), n_upcoming), 2):
                ko = now_utc() + timedelta(hours=3 + 2 * i)
                ref = next(m.referee for m in world_matches if m.league_id == L)
                self.fixtures[fid] = self._fx(fid, L, cur_season, iso(ko), "NS",
                                              teams[i], teams[i + 1], ref)
                fid += 1

    # ---------------------------------------------------------- construction
    def _fx(self, fid, L, season, ko, status, h, a, ref):
        return {
            "fixture": {"id": fid, "referee": ref, "date": ko, "status": {"short": status}},
            "league": {"id": L, "season": season, "name": self.league_names[L]},
            "teams": {"home": {"id": h, "name": f"Team{h}"}, "away": {"id": a, "name": f"Team{a}"}},
        }

    def _played(self, m):
        f = self._fx(m.fixture_id, m.league_id, m.season, m.kickoff, "FT", m.home_id, m.away_id, m.referee)
        ev = [{"time": {"elapsed": 12, "extra": None}, "team": {"id": m.home_id},
               "type": "Card", "detail": "Yellow Card", "comments": None}]
        for team, n, n_sc in ((m.home_id, m.home_pens, m.home_pen_goals), (m.away_id, m.away_pens, m.away_pen_goals)):
            for i, minute in enumerate(self.rng.sample(range(1, 91), n)):
                ev.append({"time": {"elapsed": minute, "extra": None},
                           "team": {"id": team}, "type": "Goal",
                           "detail": "Penalty" if i < n_sc else "Missed Penalty",
                           "comments": None})
        f["goals"] = {"home": m.home_goals, "away": m.away_goals}
        f["score"] = {"fulltime": {"home": m.home_goals, "away": m.away_goals}}
        # bruit qui NE doit PAS être compté
        if m.fixture_id % 7 == 0:
            ev.append({"time": {"elapsed": 120, "extra": None}, "team": {"id": m.home_id},
                       "type": "Goal", "detail": "Penalty", "comments": "Penalty Shootout"})
            ev.append({"time": {"elapsed": 105, "extra": None}, "team": {"id": m.away_id},
                       "type": "Goal", "detail": "Penalty", "comments": None})
            ev.append({"time": {"elapsed": 40, "extra": None}, "team": {"id": m.away_id},
                       "type": "Var", "detail": "Penalty cancelled", "comments": None})
        f["events"] = [] if m.fixture_id in self.no_events_ids else ev
        return f

    # ------------------------------------------------------------------ HTTP
    def get(self, url, params=None, timeout=None):
        params = params or {}
        ep = url.split("api-sports.io/")[-1]
        self.log.append((ep, dict(params)))
        if ep == "status":
            return FakeResponse({"errors": [], "response": {
                "subscription": {"plan": "Pro"},
                "requests": {"current": self.used, "limit_day": self.daily_limit}}}, {})
        if self.used >= self.daily_limit:
            return FakeResponse({"errors": {"requests": "You have reached the request limit for the day"},
                                 "response": []}, {"x-ratelimit-requests-remaining": "0"})
        self.used += 1
        hdr = {"x-ratelimit-requests-remaining": str(self.daily_limit - self.used),
               "x-ratelimit-requests-limit": str(self.daily_limit), "x-ratelimit-remaining": "250"}
        if ep == "leagues":
            L = int(params["id"])
            if L not in self.league_names:
                return FakeResponse({"errors": [], "response": []}, hdr)
            return FakeResponse({"errors": [], "response": [{
                "league": {"id": L, "name": self.league_names[L], "type": "League"},
                "country": {"name": "Testland"},
                "seasons": [
                    {"year": 2025, "current": False, "coverage": {"fixtures": {"events": True}}},
                    {"year": 2026, "current": True, "coverage": {"fixtures": {"events": True}}},
                ]}]}, hdr)
        if ep == "fixtures" and "ids" in params:
            ids = [int(x) for x in params["ids"].split("-")]
            assert len(ids) <= 20
            return FakeResponse({"errors": [], "response": [self.fixtures[i] for i in ids if i in self.fixtures]}, hdr)
        if ep == "fixtures":
            L, S = int(params["league"]), int(params["season"])
            out = []
            for f in self.fixtures.values():
                if f["league"]["id"] == L and f["league"]["season"] == S:
                    g = {k: v for k, v in f.items() if k != "events"}  # pas d'événements ici
                    out.append(g)
            return FakeResponse({"errors": [], "response": out}, hdr)
        raise AssertionError(f"endpoint inattendu {ep}")
