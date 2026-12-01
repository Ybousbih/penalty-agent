"""Données joueurs : penalties détaillés et présence récente dans l'équipe."""
from __future__ import annotations

import bisect
from collections import defaultdict


class PlayerData:
    def __init__(self):
        self.events = defaultdict(list)            # fixture_id -> [(side, winner, conceder, taker, scored)]
        self.apps = defaultdict(list)              # team_id -> [(kickoff, set(joueurs))] trié
        self.lineups = defaultdict(dict)           # fixture_id -> {"home": set, "away": set}

    @classmethod
    def load(cls, conn, league_ids) -> "PlayerData":
        pd = cls()
        q = ",".join("?" * len(league_ids))
        for r in conn.execute(
                f"""SELECT e.fixture_id, e.side, e.winner, e.conceder, e.taker, e.scored FROM pen_events e
                    JOIN fixtures f ON f.id=e.fixture_id WHERE f.league_id IN ({q})""", list(league_ids)):
            pd.events[r["fixture_id"]].append((r["side"], r["winner"], r["conceder"], r["taker"], r["scored"]))
        tmp = defaultdict(lambda: defaultdict(set))
        for r in conn.execute(
                f"""SELECT a.fixture_id, a.side, a.player, f.kickoff, f.home_id, f.away_id FROM appearances a
                    JOIN fixtures f ON f.id=a.fixture_id WHERE f.league_id IN ({q})""", list(league_ids)):
            team = r["home_id"] if r["side"] == "home" else r["away_id"]
            tmp[team][r["kickoff"]].add(r["player"])
            pd.lineups[r["fixture_id"]].setdefault(r["side"], set()).add(r["player"])
        for team, by_ko in tmp.items():
            pd.apps[team] = sorted(by_ko.items())
        return pd

    def presence(self, team_id, before: str, last_n: int = 3):
        """Joueurs ayant joué au moins un des `last_n` derniers matchs avant `before` (ISO).
        None si aucune composition connue (dans ce cas on n'ajuste pas)."""
        lst = self.apps.get(team_id)
        if not lst:
            return None
        i = bisect.bisect_left(lst, (before,))
        if i == 0:
            return None
        out = set()
        for _, players in lst[max(0, i - last_n):i]:
            out |= players
        return out
