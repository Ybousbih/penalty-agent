"""Source de données GRATUITE et sans clé : API publique d'ESPN.

  scoreboard : calendrier + résultats d'une ligue sur une période
  summary    : détail d'un match (penalties marqués / ratés / arrêtés, arbitre)

Les données sont stockées dans la même base que la source API-Football,
le modèle et le rapport fonctionnent donc à l'identique.
"""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import requests

from .db import iso, now_utc

log = logging.getLogger(__name__)

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
PLAYED = ("FT", "AET", "PEN")
TERMINAL = PLAYED + ("CANC", "ABD", "AWD")
HISTORY_MONTHS = 23  # couvre saison en cours + saison précédente (ligues « été » et « année civile »)


class Espn:
    def __init__(self, session=None, workers: int = 8, sleep=time.sleep):
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", "Mozilla/5.0 (penalty-agent)")
        self.workers = workers
        self.sleep = sleep
        self.calls = 0
        self.errors = 0

    def get(self, path: str, **params):
        url = f"{BASE}/{path}"
        for attempt in range(5):
            try:
                r = self.session.get(url, params=params, timeout=30)
            except requests.RequestException as e:
                log.warning("ESPN réseau (%s), nouvel essai", e)
                self.sleep(2 * (attempt + 1))
                continue
            self.calls += 1
            if r.status_code == 200:
                try:
                    return r.json()
                except ValueError:
                    return None
            if r.status_code in (400, 404):
                return None
            if r.status_code in (403, 429, 500, 502, 503, 504):
                self.sleep(4 * (attempt + 1))
                continue
            log.warning("ESPN HTTP %s sur %s", r.status_code, url)
            return None
        self.errors += 1
        return None

    def scoreboard(self, slug: str, day: date | None = None):
        return self.get(f"{slug}/scoreboard", **({"dates": f"{day:%Y%m%d}"} if day else {}))

    def summary(self, slug: str, event_id: int):
        return self.get(f"{slug}/summary", event=event_id)


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
def _iso_date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return iso(datetime.fromisoformat(s.replace("Z", "+00:00")))
    except ValueError:
        return None


def map_status(stype: dict) -> str:
    name = (stype.get("name") or "").upper()
    state = (stype.get("state") or "").lower()
    if "POSTPONED" in name:
        return "PST"
    if "CANCEL" in name:
        return "CANC"
    if "ABANDON" in name or "SUSPENDED" in name:
        return "ABD"
    if state == "pre":
        return "NS"
    if state == "in":
        return "LIVE"
    if state == "post":
        if "PEN" in name:
            return "PEN"
        if "AET" in name or "EXTRA" in name:
            return "AET"
        return "FT" if stype.get("completed", True) else "ABD"
    return "TBD"


def parse_event(ev: dict, default_season: int | None) -> dict | None:
    comps = ev.get("competitions") or [{}]
    comp = comps[0]
    teams = {c.get("homeAway"): c for c in comp.get("competitors") or []}
    if "home" not in teams or "away" not in teams:
        return None
    stype = ((comp.get("status") or ev.get("status") or {}).get("type")) or {}
    season = (ev.get("season") or {}).get("year") or default_season

    def team(c):
        t = c.get("team") or {}
        return int(t.get("id") or c.get("id")), t.get("displayName") or t.get("name") or "?"

    hid, hname = team(teams["home"])
    aid, aname = team(teams["away"])
    status = map_status(stype)

    def score(c):
        try:
            return int(c.get("score")) if status in PLAYED else None
        except (TypeError, ValueError):
            return None

    return {
        "home_goals": score(teams["home"]), "away_goals": score(teams["away"]),
        "id": int(ev["id"]), "season": season, "kickoff": _iso_date(ev.get("date") or comp.get("date")),
        "status": status, "home_id": hid, "home_name": hname,
        "away_id": aid, "away_name": aname,
    }


_MIN = re.compile(r"(\d+)\s*'?\s*(?:\+\s*(\d+))?")


def _minute(play: dict) -> tuple[int | None, int]:
    clock = play.get("clock") or {}
    disp = clock.get("displayValue") or ""
    m = _MIN.search(disp)
    if m:
        return int(m.group(1)), int(m.group(2) or 0)
    v = clock.get("value")
    if isinstance(v, (int, float)):
        return int(v // 60), 0
    return None, 0


def is_penalty_play(play: dict) -> bool:
    t = play.get("type") or {}
    text = f"{t.get('text') or ''} {t.get('type') or ''}".lower()
    if play.get("shootout") or "shootout" in text or "own goal" in text:
        return False
    if play.get("penaltyKick") is True:
        return True
    return "penalty" in text and any(w in text for w in ("scored", "missed", "saved", "goal"))


def _is_scored(play: dict) -> bool:
    t = play.get("type") or {}
    text = f"{t.get('text') or ''} {t.get('type') or ''}".lower()
    if "missed" in text or "saved" in text:
        return False
    return "scored" in text or bool(play.get("scoringPlay")) or (play.get("penaltyKick") is True and "goal" in text)


def penalties_from_summary(summ: dict, home_id: int, away_id: int):
    """(pen. dom, pen. ext, pen. réussis dom, pen. réussis ext, données_disponibles)."""
    plays = list(summ.get("keyEvents") or [])
    header_comp = ((summ.get("header") or {}).get("competitions") or [{}])[0]
    plays += list(header_comp.get("details") or [])
    if not plays:
        return 0, 0, 0, 0, False
    # couverture incomplète : des buts au score mais aucun but dans le détail
    try:
        goals = sum(int(c.get("score") or 0) for c in header_comp.get("competitors") or [])
    except (TypeError, ValueError):
        goals = 0
    goal_plays = sum(1 for p in plays if p.get("scoringPlay")
                     or "goal" in str((p.get("type") or {}).get("text", "")).lower())
    if goals > 0 and goal_plays == 0:
        return 0, 0, 0, 0, False
    found = {}  # (équipe, minute) -> réussi ?
    for p in plays:
        if not is_penalty_play(p):
            continue
        period = (p.get("period") or {}).get("number")
        base, extra = _minute(p)
        if period is not None:
            if period not in (1, 2):
                continue
        elif base is None or base > 90:
            continue
        tid = (p.get("team") or {}).get("id")
        tid = int(tid) if tid is not None and str(tid).isdigit() else None
        key = (tid, base, extra)
        found[key] = found.get(key, False) or _is_scored(p)
    h = a = hs = as_ = 0
    for (tid, _, _), scored in found.items():
        if tid == home_id:
            h += 1
            hs += scored
        elif tid == away_id:
            a += 1
            as_ += scored
    return h, a, hs, as_, True


def referee_from_summary(summ: dict) -> str | None:
    officials = (summ.get("gameInfo") or {}).get("officials") or []
    for o in officials:
        pos = o.get("position") or {}
        label = f"{pos.get('name') or ''} {pos.get('displayName') or ''}".lower()
        if "referee" in label and not any(w in label for w in ("assistant", "video", "fourth", "var")):
            return o.get("fullName") or o.get("displayName")
    if officials:
        o = sorted(officials, key=lambda x: x.get("order", 99))[0]
        return o.get("fullName") or o.get("displayName")
    return None


# --------------------------------------------------------------------------
# Synchronisation
# --------------------------------------------------------------------------
def upsert(conn, slug: str, f: dict):
    conn.execute(
        """INSERT INTO fixtures(id,league_id,season,kickoff,status,home_id,home_name,away_id,away_name,
                                home_goals,away_goals,updated_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET kickoff=excluded.kickoff, status=excluded.status,
             season=excluded.season, home_name=excluded.home_name, away_name=excluded.away_name,
             home_goals=COALESCE(excluded.home_goals, fixtures.home_goals),
             away_goals=COALESCE(excluded.away_goals, fixtures.away_goals),
             updated_at=excluded.updated_at""",
        (f["id"], slug, f["season"], f["kickoff"], f["status"], f["home_id"], f["home_name"],
         f["away_id"], f["away_name"], f.get("home_goals"), f.get("away_goals"), iso(now_utc())),
    )


def _calendar_dates(lg: dict) -> set:
    """Jours de match d'après le calendrier ESPN (liste de dates, ou de
    phases avec début/fin pour les coupes)."""
    out = set()

    def parse(x):
        try:
            return datetime.fromisoformat(str(x).replace("Z", "+00:00")).date()
        except ValueError:
            return None

    def walk(items):
        for c in items or []:
            if isinstance(c, dict):
                if c.get("entries"):
                    walk(c["entries"])
                    continue
                a, b = parse(c.get("startDate") or c.get("value") or ""), parse(c.get("endDate") or "")
                if a and b and 0 <= (b - a).days <= 400:
                    out.update(a + timedelta(days=i) for i in range((b - a).days + 1))
                elif a:
                    out.add(a)
            else:
                d = parse(c)
                if d:
                    out.add(d)

    walk(lg.get("calendar"))
    return out


def _store_events(conn, slug: str, sb: dict) -> list[str]:
    lg = (sb.get("leagues") or [{}])[0]
    default_season = (lg.get("season") or {}).get("year")
    statuses = []
    for ev in sb.get("events") or []:
        f = parse_event(ev, default_season)
        if f and f["kickoff"]:
            upsert(conn, slug, f)
            statuses.append(f["status"])
    return statuses


def sync_league_calendar(espn: Espn, conn, slug: str, today: date) -> dict:
    """ESPN n'accepte qu'UNE date par requête : on lit le calendrier de la
    ligue (jours où il y a des matchs) puis on télécharge ces jours-là."""
    info = {"name": None, "events": 0, "ok": True, "days": 0}
    start = today - timedelta(days=HISTORY_MONTHS * 31)
    end = today + timedelta(days=2)
    done = {r["month"] for r in conn.execute(
        "SELECT month FROM month_sync WHERE league_id=? AND state='complete'", (slug,))}
    cal = set()
    for probe in (None, today - timedelta(days=180), today - timedelta(days=365), today - timedelta(days=545)):
        if probe is not None and probe.isoformat() in done and cal:
            continue
        sb = espn.get(f"{slug}/scoreboard", **({"dates": f"{probe:%Y%m%d}"} if probe else {}))
        if sb is None:
            if probe is None:
                info["ok"] = False
                return info
            continue
        lg = (sb.get("leagues") or [{}])[0]
        info["name"] = info["name"] or lg.get("name")
        cal |= _calendar_dates(lg)
        info["events"] += len(_store_events(conn, slug, sb))
    if len(cal) < 10:  # calendrier absent ou incomplet : tous les jours de la période
        cal = {start + timedelta(days=i) for i in range((end - start).days + 1)}
    cal |= {today + timedelta(days=i) for i in range(-3, 3)}  # résultats récents + matchs à venir
    days = sorted(d for d in cal if start <= d <= end and d.isoformat() not in done)

    def fetch(d):
        return d, espn.get(f"{slug}/scoreboard", dates=f"{d:%Y%m%d}")

    with ThreadPoolExecutor(max_workers=espn.workers) as pool:
        for d, sb in pool.map(fetch, days):
            if sb is None:
                continue
            statuses = _store_events(conn, slug, sb)
            info["events"] += len(statuses)
            info["days"] += 1
            complete = d < today - timedelta(days=4) and all(s in TERMINAL + ("PST",) for s in statuses)
            conn.execute(
                "INSERT INTO month_sync(league_id,month,state,last_sync) VALUES(?,?,?,?) "
                "ON CONFLICT(league_id,month) DO UPDATE SET state=excluded.state, last_sync=excluded.last_sync",
                (slug, d.isoformat(), "complete" if complete else "partial", iso(now_utc())))
    conn.commit()
    log.info("%-18s %-35s %4d jours téléchargés, %5d matchs", slug, info["name"], info["days"], info["events"])
    if info["name"]:
        row = conn.execute("SELECT MAX(season) s FROM fixtures WHERE league_id=?", (slug,)).fetchone()
        conn.execute(
            "INSERT INTO leagues(id,name,country,type,current_season,events_coverage,checked_at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
            "current_season=excluded.current_season, checked_at=excluded.checked_at",
            (slug, info["name"], None, None, row["s"], "{}", iso(now_utc())),
        )
        conn.commit()
    return info


def store_details(conn, fid: int, summ: dict, home_name: str, away_name: str):
    """Commentaire (tirs dans la surface, penalties détaillés), stats d'équipe, compositions."""
    from .commentary import norm_name, parse_commentary, parse_rosters, team_stats
    com = parse_commentary(summ, home_name or "", away_name or "")
    st = team_stats(summ)
    for side in ("home", "away"):
        t = st.get(side) or {}
        conn.execute(
            "INSERT OR REPLACE INTO match_stats(fixture_id,side,box_shots,shots,corners,possession,crosses,xg) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (fid, side, (com["box"] or {}).get(side) if com["box"] else None,
             t.get("shots"), t.get("corners"), t.get("possession"), t.get("crosses"),
             (com["xg"] or {}).get(side) if com["xg"] else None))
    conn.execute("DELETE FROM pen_events WHERE fixture_id=?", (fid,))
    for p in com["pens"]:
        conn.execute("INSERT INTO pen_events VALUES(?,?,?,?,?,?,?,?)",
                     (fid, p["side"], p["idx"], norm_name(p["winner"]) or None, norm_name(p["conceder"]) or None,
                      norm_name(p["taker"]) or None, p["scored"], p["handball"]))
    for side, players in parse_rosters(summ).items():
        for name, starter in players.items():
            conn.execute("INSERT OR REPLACE INTO appearances VALUES(?,?,?,?)", (fid, side, name, starter))


def pending_summaries(conn, slugs) -> list[tuple[str, int, int, int, str]]:
    q = ",".join("?" * len(slugs))
    retry_after = iso(now_utc() - timedelta(days=3))
    rows = conn.execute(
        f"""SELECT f.league_id, f.id, f.home_id, f.away_id, f.status FROM fixtures f
            JOIN (SELECT league_id, MAX(season) s FROM fixtures
                  WHERE status IN ('FT','AET','PEN') GROUP BY league_id) c ON c.league_id=f.league_id
            WHERE f.league_id IN ({q}) AND f.season >= c.s - 1
              AND f.status IN ('FT','AET','PEN')
              AND (f.events_state=0 OR (f.events_state=2 AND f.kickoff > ?))
            ORDER BY f.kickoff DESC""",
        list(slugs) + [retry_after],
    ).fetchall()
    return [(r["league_id"], r["id"], r["home_id"], r["away_id"], r["status"]) for r in rows]


def upcoming_without_referee(conn, slugs, hours: float = 48):
    q = ",".join("?" * len(slugs))
    rows = conn.execute(
        f"""SELECT league_id, id FROM fixtures WHERE league_id IN ({q}) AND status IN ('NS','TBD')
            AND referee IS NULL AND kickoff BETWEEN ? AND ?""",
        list(slugs) + [iso(now_utc()), iso(now_utc() + timedelta(hours=hours))],
    ).fetchall()
    return [(r["league_id"], r["id"]) for r in rows]


def sync_summaries(espn: Espn, conn, items, max_items: int | None = None) -> int:
    items = items[:max_items] if max_items else items
    done = 0

    def fetch(it):
        return it, espn.summary(it[0], it[1])

    with ThreadPoolExecutor(max_workers=espn.workers) as pool:
        for n, (it, summ) in enumerate(pool.map(fetch, items), 1):
            slug, fid, hid, aid, _ = it
            if summ is None:
                continue
            names = conn.execute("SELECT home_name, away_name FROM fixtures WHERE id=?", (fid,)).fetchone()
            store_details(conn, fid, summ, names["home_name"], names["away_name"])
            ref = referee_from_summary(summ)
            h, a, hs, as_, ok = penalties_from_summary(summ, hid, aid)
            if ok:
                conn.execute(
                    "UPDATE fixtures SET events_state=1, home_pens=?, away_pens=?, home_pen_goals=?, "
                    "away_pen_goals=?, referee=COALESCE(?, referee) WHERE id=?", (h, a, hs, as_, ref, fid))
                done += 1
            else:
                conn.execute("UPDATE fixtures SET events_state=2, referee=COALESCE(?, referee) WHERE id=?",
                             (ref, fid))
            if n % 200 == 0:
                conn.commit()
                log.info("Résumés de matchs : %d / %d", n, len(items))
    conn.commit()
    return done


def sync_referees(espn: Espn, conn, items) -> int:
    def fetch(it):
        return it, espn.summary(it[0], it[1])

    n = 0
    with ThreadPoolExecutor(max_workers=espn.workers) as pool:
        for (slug, fid), summ in pool.map(fetch, items):
            ref = referee_from_summary(summ) if summ else None
            if ref:
                conn.execute("UPDATE fixtures SET referee=? WHERE id=?", (ref, fid))
                n += 1
    conn.commit()
    return n


def migrate_new_columns(conn):
    """Bases créées avant l'ajout des penalties réussis et du score :
    on complète sans tout retélécharger."""
    conn.execute("UPDATE fixtures SET home_pen_goals=0, away_pen_goals=0 WHERE events_state=1 "
                 "AND home_pens=0 AND away_pens=0 AND home_pen_goals IS NULL")
    n = conn.execute("UPDATE fixtures SET events_state=0 WHERE events_state=1 AND "
                     "(home_pens+away_pens)>0 AND home_pen_goals IS NULL").rowcount
    missing = conn.execute("SELECT DISTINCT league_id FROM fixtures WHERE status IN ('FT','AET','PEN') "
                           "AND home_goals IS NULL").fetchall()
    for r in missing:  # scores manquants : on relit les journées concernées
        conn.execute("DELETE FROM month_sync WHERE league_id=? AND month NOT LIKE 'fd-%'", (r["league_id"],))
    # v3 : commentaire détaillé (surface, joueurs) et compositions -> relire les résumés
    n3 = conn.execute("UPDATE fixtures SET events_state=0 WHERE events_state=1 AND "
                      "id NOT IN (SELECT fixture_id FROM match_stats)").rowcount
    # v4 : xG maison (commentaire) -> relire les résumés qui avaient un commentaire
    n3 += conn.execute("UPDATE fixtures SET events_state=0 WHERE events_state=1 AND id IN "
                       "(SELECT fixture_id FROM match_stats WHERE box_shots IS NOT NULL AND xg IS NULL)").rowcount
    if n or missing or n3:
        log.info("Migration : %d matchs avec penalty à relire, %d ligues à rescanner pour les scores, "
                 "%d résumés à relire pour les joueurs et la surface", n, len(missing), n3)
    conn.commit()


def run_sync_espn(espn: Espn, conn, league_cfgs, max_summaries: int | None = None,
                  football_data_key: str | None = None) -> dict:
    today = now_utc().date()
    slugs = [c["espn"] for c in league_cfgs if c.get("espn")]
    summary = {"warnings": [], "quota_hit": False, "events_added": 0, "leagues": {}}
    migrate_new_columns(conn)
    for c in league_cfgs:
        slug = c.get("espn")
        if not slug:
            continue
        info = sync_league_calendar(espn, conn, slug, today)
        summary["leagues"][slug] = info
        if not info["events"] and not info["name"]:
            row = conn.execute("SELECT name FROM leagues WHERE id=?", (slug,)).fetchone()
            if not row:
                summary["warnings"].append(f"Ligue « {c.get('name')} » ({slug}) introuvable chez ESPN.")
    log.info("Calendriers à jour (%d requêtes)", espn.calls)
    pend = pending_summaries(conn, slugs)
    log.info("%d matchs terminés à analyser", len(pend))
    summary["events_added"] = sync_summaries(espn, conn, pend, max_summaries)
    if football_data_key:  # ESPN ne donne pas les arbitres : football-data.org les complète
        from .footballdata import FootballData, enrich_referees
        summary["referees"] = enrich_referees(FootballData(football_data_key), conn, slugs)
    summary["events_pending"] = len(pending_summaries(conn, slugs))
    summary["calls"] = espn.calls
    summary["remaining"] = None
    return summary
