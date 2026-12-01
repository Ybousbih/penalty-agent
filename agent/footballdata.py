"""football-data.org (clé gratuite) : sert à compléter les ARBITRES des
matchs ESPN pour les grandes compétitions (ESPN ne les fournit pas).
Le plan gratuit ne donne pas le détail des buts, donc pas de penalties."""
from __future__ import annotations

import difflib
import logging
import re
import time
import unicodedata
from datetime import datetime, timedelta

import requests

from .db import iso, now_utc

log = logging.getLogger(__name__)

BASE = "https://api.football-data.org/v4"
CODES = {  # identifiant ESPN -> code football-data.org (plan gratuit)
    "fra.1": "FL1", "eng.1": "PL", "eng.2": "ELC", "esp.1": "PD", "ita.1": "SA",
    "ger.1": "BL1", "ned.1": "DED", "por.1": "PPL", "uefa.champions": "CL", "bra.1": "BSA",
}
STOP = {"fc", "afc", "cf", "sc", "ac", "as", "ss", "us", "ssc", "sv", "vfb", "vfl", "tsg", "fsv", "club",
        "de", "la", "le", "the", "and", "calcio", "cd", "ud", "rc", "rcd", "sd", "ca", "bc", "1", "04", "05",
        "09", "1899", "1901", "1907", "1909", "1846", "hsc", "osc", "ogc", "aj", "fk", "sk", "nk", "if", "bk"}


class FootballData:
    def __init__(self, key: str, min_interval: float = 6.5, session=None, sleep=time.sleep):
        self.session = session or requests.Session()
        self.session.headers["X-Auth-Token"] = key
        self.min_interval, self.sleep = min_interval, sleep
        self._last = 0.0
        self.calls = 0

    def get(self, path: str, **params):
        for attempt in range(4):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.session.get(f"{BASE}/{path}", params=params, timeout=30)
            except requests.RequestException as e:
                log.warning("football-data réseau : %s", e)
                self.sleep(10)
                continue
            self.calls += 1
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                self.sleep(61)
                continue
            log.warning("football-data HTTP %s : %s", r.status_code, r.text[:200])
            return None
        return None


def _norm(name: str) -> str:
    name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    toks = [t for t in re.split(r"[^a-z0-9]+", name) if t and t not in STOP]
    return " ".join(toks)


def similarity(a: str, b: str) -> float:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    ta, tb = set(na.split()), set(nb.split())
    jac = len(ta & tb) / len(ta | tb)
    contain = 1.0 if (na in nb or nb in na) else 0.0
    return max(jac, contain * 0.9, difflib.SequenceMatcher(None, na, nb).ratio())


def _referee(m: dict) -> str | None:
    for r in m.get("referees") or []:
        if (r.get("type") or "REFEREE") == "REFEREE" and r.get("name"):
            return r["name"]
    return None


def match_fixture(conn, slug: str, m: dict) -> int | None:
    ko = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00"))
    cands = conn.execute(
        "SELECT id, home_name, away_name FROM fixtures WHERE league_id=? AND kickoff BETWEEN ? AND ?",
        (slug, iso(ko - timedelta(hours=3)), iso(ko + timedelta(hours=3))),
    ).fetchall()
    best, best_s = None, 0.0
    for c in cands:
        s = (similarity(c["home_name"], (m.get("homeTeam") or {}).get("name") or "")
             + similarity(c["away_name"], (m.get("awayTeam") or {}).get("name") or "")) / 2
        if s > best_s:
            best, best_s = c["id"], s
    return best if best_s >= 0.45 else None


def enrich_referees(fd: FootballData, conn, slugs) -> dict:
    stats = {"matched": 0, "unmatched": 0, "calls_before": fd.calls}
    for slug in slugs:
        code = CODES.get(slug)
        if not code:
            continue
        row = conn.execute("SELECT MAX(season) s FROM fixtures WHERE league_id=?", (slug,)).fetchone()
        if not row or row["s"] is None:
            continue
        for season in (row["s"], row["s"] - 1):
            tag = f"fd-{season}"
            done = conn.execute("SELECT state FROM month_sync WHERE league_id=? AND month=?", (slug, tag)).fetchone()
            if done and done["state"] == "complete":
                continue
            data = fd.get(f"competitions/{code}/matches", season=season)
            if not data:
                continue
            all_final = True
            for m in data.get("matches") or []:
                if m.get("status") not in ("FINISHED", "AWARDED", "CANCELLED"):
                    all_final = False
                ref = _referee(m)
                if not ref:
                    continue
                fid = match_fixture(conn, slug, m)
                if fid:
                    conn.execute("UPDATE fixtures SET referee=? WHERE id=?", (ref, fid))
                    stats["matched"] += 1
                else:
                    stats["unmatched"] += 1
            state = "complete" if (all_final and season < row["s"]) else "partial"
            conn.execute(
                "INSERT INTO month_sync(league_id,month,state,last_sync) VALUES(?,?,?,?) "
                "ON CONFLICT(league_id,month) DO UPDATE SET state=excluded.state, last_sync=excluded.last_sync",
                (slug, tag, state, iso(now_utc())))
            conn.commit()
    stats["calls"] = fd.calls - stats.pop("calls_before")
    log.info("Arbitres football-data : %s", stats)
    return stats
