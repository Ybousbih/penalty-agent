"""Collecte : ligues -> calendrier/résultats -> événements (penalties).

Ordre de priorité pour économiser le quota :
  1. infos des ligues (1 requête par ligue, rafraîchie chaque semaine)
  2. calendrier de la saison en cours (1 requête par ligue et par exécution)
  3. événements des matchs terminés de la saison en cours (20 matchs / requête)
  4. calendrier + événements de la saison précédente (une seule fois)
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta

from .api import PlanError, QuotaExhausted
from .db import iso, now_utc

log = logging.getLogger(__name__)

PLAYED = ("FT", "AET", "PEN")
TERMINAL = PLAYED + ("AWD", "WO", "CANC", "ABD")
UPCOMING = ("NS", "TBD")
PEN_DETAILS = {"penalty", "missed penalty"}


# --------------------------------------------------------------------------
# Comptage des penalties dans la liste d'événements d'un match
# --------------------------------------------------------------------------
def count_penalties(events, home_id: int, away_id: int, with_goals: bool = False):
    """Penalties obtenus par chaque équipe dans le temps réglementaire
    (90' + arrêts de jeu). Exclut prolongations, tirs au but, et les
    penalties annulés par la VAR (ils n'apparaissent pas comme tirés)."""
    seen = set()
    home = away = home_s = away_s = 0
    for ev in events or []:
        if (ev.get("type") or "").strip().lower() == "var":
            continue
        detail = (ev.get("detail") or "").strip().lower()
        if detail not in PEN_DETAILS:
            continue
        comments = (ev.get("comments") or "").lower()
        if "shootout" in comments or "tirs au but" in comments:
            continue
        t = ev.get("time") or {}
        elapsed = t.get("elapsed")
        if elapsed is None or elapsed > 90:
            continue
        team_id = (ev.get("team") or {}).get("id")
        key = (team_id, elapsed, t.get("extra"))
        if key in seen:  # penalty à retirer = 1 seul penalty obtenu
            continue
        seen.add(key)
        scored = detail == "penalty"
        if team_id == home_id:
            home += 1
            home_s += scored
        elif team_id == away_id:
            away += 1
            away_s += scored
    return (home, away, home_s, away_s) if with_goals else (home, away)


# --------------------------------------------------------------------------
# Ligues
# --------------------------------------------------------------------------
def sync_leagues(api, conn, league_cfgs, max_age_days: int = 7) -> list[str]:
    warnings = []
    limit = iso(now_utc() - timedelta(days=max_age_days))
    for cfg in league_cfgs:
        if not cfg.get("api_football"):
            continue
        lid = int(cfg["api_football"])
        row = conn.execute("SELECT checked_at FROM leagues WHERE id=?", (lid,)).fetchone()
        if row and row["checked_at"] and row["checked_at"] > limit:
            continue
        resp = api.get("leagues", id=lid)
        if not resp:
            warnings.append(f"Ligue id={lid} ({cfg.get('name')}) introuvable dans l'API.")
            continue
        item = resp[0]
        lg, country = item.get("league", {}), item.get("country", {})
        seasons = item.get("seasons") or []
        cur = next((s["year"] for s in seasons if s.get("current")), None)
        if cur is None and seasons:
            cur = max(s["year"] for s in seasons)
        coverage = {
            str(s["year"]): bool(((s.get("coverage") or {}).get("fixtures") or {}).get("events", True))
            for s in seasons
        }
        conn.execute(
            "INSERT INTO leagues(id,name,country,type,current_season,events_coverage,checked_at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
            "country=excluded.country, type=excluded.type, current_season=excluded.current_season, "
            "events_coverage=excluded.events_coverage, checked_at=excluded.checked_at",
            (lid, lg.get("name"), country.get("name"), lg.get("type"), cur,
             json.dumps(coverage), iso(now_utc())),
        )
        conn.commit()
        expected = (cfg.get("name") or "").strip().lower()
        got = (lg.get("name") or "").strip().lower()
        if expected and expected not in got and got not in expected:
            warnings.append(
                f"Vérifie l'id {lid} : l'API dit « {lg.get('name')} » ({country.get('name')}), "
                f"la config dit « {cfg.get('name')} »."
            )
        for year in (cur, (cur or 0) - 1):
            if cur and not coverage.get(str(year), True):
                warnings.append(f"{lg.get('name')} {year} : pas d'événements dans l'API (ligue ignorée pour cette saison).")
    return warnings


def league_seasons(conn, league_id: int) -> tuple[int | None, int | None, dict]:
    row = conn.execute(
        "SELECT current_season, events_coverage FROM leagues WHERE id=?", (league_id,)
    ).fetchone()
    if not row or row["current_season"] is None:
        return None, None, {}
    cov = json.loads(row["events_coverage"] or "{}")
    return row["current_season"], row["current_season"] - 1, cov


# --------------------------------------------------------------------------
# Calendrier / résultats
# --------------------------------------------------------------------------
def upsert_fixture(conn, f: dict):
    fx, lg, teams = f["fixture"], f["league"], f["teams"]
    status = ((fx.get("status") or {}).get("short") or "")
    ft = ((f.get("score") or {}).get("fulltime") or {})
    goals = f.get("goals") or {}
    hg = ft.get("home") if ft.get("home") is not None else goals.get("home")
    ag = ft.get("away") if ft.get("away") is not None else goals.get("away")
    if status not in PLAYED:
        hg = ag = None
    conn.execute(
        """INSERT INTO fixtures(id,league_id,season,kickoff,status,home_id,home_name,
                                away_id,away_name,referee,home_goals,away_goals,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET kickoff=excluded.kickoff, status=excluded.status,
             home_name=excluded.home_name, away_name=excluded.away_name,
             referee=COALESCE(excluded.referee, fixtures.referee),
             home_goals=COALESCE(excluded.home_goals, fixtures.home_goals),
             away_goals=COALESCE(excluded.away_goals, fixtures.away_goals),
             updated_at=excluded.updated_at""",
        (
            fx["id"], lg["id"], lg["season"], fx.get("date"), status,
            teams["home"]["id"], teams["home"].get("name"),
            teams["away"]["id"], teams["away"].get("name"),
            (fx.get("referee") or None), hg, ag, iso(now_utc()),
        ),
    )


def sync_fixtures(api, conn, league_id: int, season: int, is_current: bool,
                  min_age_hours: float = 2.0) -> str:
    row = conn.execute(
        "SELECT state,last_sync FROM season_sync WHERE league_id=? AND season=?",
        (league_id, season),
    ).fetchone()
    if row:
        if row["state"] == "complete":
            return "skip"
        if row["state"] == "no_access" and row["last_sync"] > iso(now_utc() - timedelta(days=7)):
            return "no_access"
        if row["last_sync"] and row["last_sync"] > iso(now_utc() - timedelta(hours=min_age_hours)):
            return "fresh"
    try:
        resp = api.get("fixtures", league=league_id, season=season)
    except PlanError as e:
        log.warning("Ligue %s saison %s non incluse dans ton abonnement : %s", league_id, season, e)
        _set_sync(conn, league_id, season, "no_access")
        return "no_access"
    for f in resp:
        upsert_fixture(conn, f)
    all_done = bool(resp) and all(
        ((f["fixture"].get("status") or {}).get("short") in TERMINAL) for f in resp
    )
    _set_sync(conn, league_id, season, "complete" if (all_done and not is_current) else "partial")
    conn.commit()
    return "ok"


def _set_sync(conn, league_id, season, state):
    conn.execute(
        "INSERT INTO season_sync(league_id,season,state,last_sync) VALUES(?,?,?,?) "
        "ON CONFLICT(league_id,season) DO UPDATE SET state=excluded.state, last_sync=excluded.last_sync",
        (league_id, season, state, iso(now_utc())),
    )
    conn.commit()


# --------------------------------------------------------------------------
# Événements (penalties)
# --------------------------------------------------------------------------
def pending_event_ids(conn, league_season_pairs: list[tuple[int, int]]) -> list[int]:
    if not league_season_pairs:
        return []
    retry_after = iso(now_utc() - timedelta(days=3))
    clause = " OR ".join("(league_id=? AND season=?)" for _ in league_season_pairs)
    params = [x for pair in league_season_pairs for x in pair]
    rows = conn.execute(
        f"""SELECT id FROM fixtures
            WHERE ({clause})
              AND status IN ('FT','AET','PEN')
              AND (events_state=0 OR (events_state=2 AND kickoff > ?))
            ORDER BY kickoff DESC""",
        params + [retry_after],
    ).fetchall()
    return [r["id"] for r in rows]


def sync_events(api, conn, fixture_ids: list[int], batch: int = 20) -> int:
    done = 0
    for i in range(0, len(fixture_ids), batch):
        chunk = fixture_ids[i:i + batch]
        resp = api.get("fixtures", ids="-".join(str(x) for x in chunk))
        returned = set()
        for f in resp:
            fid = f["fixture"]["id"]
            returned.add(fid)
            upsert_fixture(conn, f)
            events = f.get("events")
            if events is None:  # repli : endpoint dédié
                events = api.get("fixtures/events", fixture=fid)
            status = (f["fixture"].get("status") or {}).get("short")
            if status not in PLAYED:
                continue
            if not events:
                conn.execute(
                    "UPDATE fixtures SET events_state=2, home_pens=NULL, away_pens=NULL WHERE id=?",
                    (fid,),
                )
                continue
            hp, ap, hs, as_ = count_penalties(events, f["teams"]["home"]["id"], f["teams"]["away"]["id"],
                                              with_goals=True)
            conn.execute(
                "UPDATE fixtures SET events_state=1, home_pens=?, away_pens=?, home_pen_goals=?, "
                "away_pen_goals=? WHERE id=?",
                (hp, ap, hs, as_, fid),
            )
            done += 1
        for fid in set(chunk) - returned:
            conn.execute("UPDATE fixtures SET events_state=2 WHERE id=?", (fid,))
        conn.commit()
    return done


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def run_sync(api, conn, league_cfgs) -> dict:
    summary = {"warnings": [], "quota_hit": False, "events_added": 0}
    try:
        summary["warnings"] += sync_leagues(api, conn, league_cfgs)
        ids = [int(c["api_football"]) for c in league_cfgs if c.get("api_football")]
        current_pairs, previous_pairs = [], []
        for lid in ids:
            cur, prev, cov = league_seasons(conn, lid)
            if cur is None:
                continue
            if cov.get(str(cur), True):
                current_pairs.append((lid, cur))
            if cov.get(str(prev), True):
                previous_pairs.append((lid, prev))

        # 2. calendrier saison en cours
        for lid, season in current_pairs:
            sync_fixtures(api, conn, lid, season, is_current=True)
        # 3. événements saison en cours
        summary["events_added"] += sync_events(api, conn, pending_event_ids(conn, current_pairs))
        # 4. saison précédente
        for lid, season in previous_pairs:
            sync_fixtures(api, conn, lid, season, is_current=False)
        summary["events_added"] += sync_events(api, conn, pending_event_ids(conn, previous_pairs))
    except QuotaExhausted as e:
        log.warning("%s Reprise automatique à la prochaine exécution.", e)
        summary["quota_hit"] = True
    pairs = []
    for c in league_cfgs:
        if not c.get("api_football"):
            continue
        lid = int(c["api_football"])
        cur, prev, _ = league_seasons(conn, lid)
        if cur:
            pairs += [(lid, cur), (lid, prev)]
    summary["events_pending"] = len(pending_event_ids(conn, pairs))
    summary["calls"] = api.calls
    summary["remaining"] = api.remaining_day
    return summary
