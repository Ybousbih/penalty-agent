"""Lecture du commentaire minute par minute d'ESPN (format Opta) :
  - tirs par zone -> nombre de tirs DANS LA SURFACE par équipe
  - penalties : joueur qui obtient la faute, joueur qui la concède, tireur, réussi ou non
  - compositions (joueurs ayant joué le match)
"""
from __future__ import annotations

import re
import unicodedata

INSIDE = ("centre of the box", "left side of the box", "right side of the box",
          "six yard box", "very close range")

RE_WIN = re.compile(r"^Penalty (?P<team>[^.]+)\. (?P<player>.+?) draws a foul in the penalty area", re.I)
RE_CONC = re.compile(r"^Penalty conceded by (?P<player>.+?) \((?P<team>[^)]+)\) (?P<how>after a foul|with a handball)",
                     re.I)
RE_SCORED = re.compile(r"(?P<player>[^.!]+?) \((?P<team>[^)]+)\) converts the penalty", re.I)
RE_MISSED = re.compile(r"Penalty (?:missed|saved)!.*?\.\s*(?P<player>[^.!]+?) \((?P<team>[^)]+)\) fails to capitalise",
                       re.I)
RE_SHOT_TEAM = re.compile(r"^(?:Attempt (?:missed|saved|blocked)|Goal!)[^.]*\.(?:[^.]*\d+\.)?\s*(?P<player>[^(]+?) "
                          r"\((?P<team>[^)]+)\)")


def shot_xg(low: str) -> float:
    """xG approximatif d'un tir d'après sa description (zone, tête, coup franc direct).
    Valeurs moyennes publiques par zone (modèles xG courants)."""
    if "very close range" in low:
        v = 0.33
    elif "six yard box" in low:
        v = 0.28
    elif "centre of the box" in low:
        v = 0.11
    elif "left side of the box" in low or "right side of the box" in low:
        v = 0.055
    elif "difficult angle" in low:
        v = 0.035
    elif "outside the box" in low:
        v = 0.03
    elif "yards" in low or "long range" in low:
        v = 0.015
    else:
        v = 0.05
    if "header" in low:
        v *= 0.55
    if "direct free kick" in low:
        v = max(v, 0.06)
    return v


def norm_name(name: str | None) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s).split())


def _side(team: str, home: str, away: str) -> str | None:
    from .footballdata import similarity
    sh, sa = similarity(team, home), similarity(team, away)
    if max(sh, sa) < 0.3:
        return None
    return "home" if sh >= sa else "away"


def parse_commentary(summ: dict, home_name: str, away_name: str) -> dict:
    """{'box': {'home': n, 'away': n} ou None, 'pens': [ {side, winner, conceder, taker, scored, handball} ]}"""
    com = sorted(summ.get("commentary") or [], key=lambda c: c.get("sequence") or 0)
    if not com:
        return {"box": None, "xg": None, "pens": []}
    box = {"home": 0, "away": 0}
    xg = {"home": 0.0, "away": 0.0}
    winners = {"home": [], "away": []}     # joueur qui obtient le penalty
    conceders = {"home": [], "away": []}   # joueur adverse qui concède (clé = équipe qui bénéficie)
    takers = {"home": [], "away": []}      # (tireur, réussi)
    for c in com:
        play = c.get("play") or {}
        text = (c.get("text") or play.get("text") or "").strip()
        period = (play.get("period") or {}).get("number")
        if period is not None and period not in (1, 2):
            continue
        low = text.lower()
        if low.startswith(("attempt missed", "attempt saved", "attempt blocked", "goal!")) and "penalty" not in low:
            team = (play.get("team") or {}).get("displayName")
            if not team:
                m = RE_SHOT_TEAM.search(text)
                team = m.group("team") if m else None
            side = _side(team, home_name, away_name) if team else None
            if side and "own goal" not in low:
                xg[side] += shot_xg(low)
                if any(z in low for z in INSIDE):
                    box[side] += 1
            continue
        m = RE_WIN.search(text)
        if m:
            side = _side(m.group("team"), home_name, away_name)
            if side:
                winners[side].append(m.group("player").strip())
            continue
        m = RE_CONC.search(text)
        if m:
            side = _side(m.group("team"), home_name, away_name)
            if side:
                other = "away" if side == "home" else "home"
                conceders[other].append((m.group("player").strip(), "handball" in m.group("how").lower()))
            continue
        m = RE_SCORED.search(text) or RE_MISSED.search(text)
        if m:
            side = _side(m.group("team"), home_name, away_name)
            if side:
                takers[side].append((m.group("player").strip(), "converts" in low))
    pens = []
    for side in ("home", "away"):
        n = max(len(winners[side]), len(conceders[side]), len(takers[side]))
        for i in range(n):
            w = winners[side][i] if i < len(winners[side]) else None
            c, hb = conceders[side][i] if i < len(conceders[side]) else (None, False)
            t, sc = takers[side][i] if i < len(takers[side]) else (None, None)
            pens.append({"side": side, "idx": i, "winner": w, "conceder": c, "handball": int(hb),
                         "taker": t, "scored": None if sc is None else int(sc)})
    return {"box": box, "xg": {k: round(v, 3) for k, v in xg.items()}, "pens": pens}


def parse_rosters(summ: dict) -> dict:
    """{'home': {nom_normalisé: titulaire(0/1)}, 'away': {...}} (joueurs ayant joué)."""
    out = {"home": {}, "away": {}}
    for r in summ.get("rosters") or []:
        side = r.get("homeAway")
        if side not in out:
            continue
        for p in r.get("roster") or []:
            starter = bool(p.get("starter"))
            if not (starter or p.get("subbedIn")):
                continue
            name = norm_name((p.get("athlete") or {}).get("displayName"))
            if name:
                out[side][name] = int(starter)
    return out


def team_stats(summ: dict) -> dict:
    """Statistiques d'équipe du boxscore : tirs, corners, possession, centres."""
    out = {}
    for t in (summ.get("boxscore") or {}).get("teams") or []:
        side = t.get("homeAway")
        vals = {s.get("name"): s.get("displayValue") for s in t.get("statistics") or []}

        def num(k):
            try:
                return float(vals.get(k))
            except (TypeError, ValueError):
                return None
        if side:
            out[side] = {"shots": num("totalShots"), "corners": num("wonCorners"),
                         "possession": num("possessionPct"), "crosses": num("totalCrosses")}
    return out
