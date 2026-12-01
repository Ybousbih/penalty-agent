"""Stockage local SQLite : tout ce qui a été téléchargé est gardé, on ne
re-télécharge jamais un match terminé (économie de quota)."""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS leagues(
    id TEXT PRIMARY KEY,           -- slug ESPN (ex. fra.1) ou id API-Football
    name TEXT, country TEXT, type TEXT,
    current_season INTEGER,
    events_coverage TEXT,          -- JSON {saison: bool}
    checked_at TEXT
);
CREATE TABLE IF NOT EXISTS season_sync(
    league_id TEXT, season INTEGER,
    state TEXT,                    -- 'partial' | 'complete' | 'no_access'
    last_sync TEXT,
    PRIMARY KEY(league_id, season)
);
CREATE TABLE IF NOT EXISTS fixtures(
    id INTEGER PRIMARY KEY,
    league_id TEXT, season INTEGER,
    kickoff TEXT,                  -- ISO 8601 UTC
    status TEXT,
    home_id INTEGER, home_name TEXT,
    away_id INTEGER, away_name TEXT,
    referee TEXT,
    home_pens INTEGER, away_pens INTEGER,
    events_state INTEGER DEFAULT 0, -- 0 à récupérer, 1 ok, 2 pas de données
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_fix_ls ON fixtures(league_id, season);
CREATE INDEX IF NOT EXISTS ix_fix_kick ON fixtures(kickoff);
CREATE INDEX IF NOT EXISTS ix_fix_ev ON fixtures(events_state, status);
CREATE TABLE IF NOT EXISTS month_sync(  -- source ESPN : mois déjà téléchargés
    league_id TEXT, month TEXT, state TEXT, last_sync TEXT,
    PRIMARY KEY(league_id, month)
);
CREATE TABLE IF NOT EXISTS match_stats(   -- stats d'équipe par match (commentaire + boxscore)
    fixture_id INTEGER, side TEXT, box_shots INTEGER, shots REAL, corners REAL,
    possession REAL, crosses REAL, PRIMARY KEY(fixture_id, side)
);
CREATE TABLE IF NOT EXISTS pen_events(    -- penalties détaillés : qui obtient, qui concède, qui tire
    fixture_id INTEGER, side TEXT, idx INTEGER, winner TEXT, conceder TEXT, taker TEXT,
    scored INTEGER, handball INTEGER, PRIMARY KEY(fixture_id, side, idx)
);
CREATE TABLE IF NOT EXISTS appearances(   -- joueurs ayant joué chaque match
    fixture_id INTEGER, side TEXT, player TEXT, starter INTEGER, PRIMARY KEY(fixture_id, side, player)
);
CREATE INDEX IF NOT EXISTS ix_app_fix ON appearances(fixture_id);
CREATE TABLE IF NOT EXISTS picks(
    fixture_id INTEGER PRIMARY KEY,
    created_at TEXT,
    prob REAL,
    fair_odds REAL
);
"""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def connect(path: str) -> sqlite3.Connection:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(fixtures)")}
    for c in ("home_pen_goals", "away_pen_goals", "home_goals", "away_goals"):
        if c not in cols:  # migration des bases existantes
            conn.execute(f"ALTER TABLE fixtures ADD COLUMN {c} INTEGER")
    scols = {r[1] for r in conn.execute("PRAGMA table_info(match_stats)")}
    if "xg" not in scols:
        conn.execute("ALTER TABLE match_stats ADD COLUMN xg REAL")
    conn.commit()
    return conn
