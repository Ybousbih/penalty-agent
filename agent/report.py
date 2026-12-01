"""Prédictions des prochains matchs, suivi des picks, mise en forme."""
from __future__ import annotations

import csv
import html
import math
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .db import iso, now_utc
from .model import Match, PenaltyModel, referee_key

JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# ----------------------------------------------------------------- données
def load_matches(conn, league_ids) -> list[Match]:
    q = ",".join("?" * len(league_ids))
    rows = conn.execute(
        f"""SELECT f.id,league_id,season,kickoff,home_id,away_id,referee,home_pens,away_pens,
                   home_pen_goals,away_pen_goals,home_goals,away_goals,
                   sh.box_shots AS home_box, sa.box_shots AS away_box, sh.xg AS home_xg, sa.xg AS away_xg
            FROM fixtures f
            LEFT JOIN match_stats sh ON sh.fixture_id=f.id AND sh.side='home'
            LEFT JOIN match_stats sa ON sa.fixture_id=f.id AND sa.side='away'
            WHERE events_state=1 AND status IN ('FT','AET','PEN') AND league_id IN ({q})""",
        list(league_ids),
    ).fetchall()
    return [Match(r["id"], r["league_id"], r["season"], r["kickoff"], r["home_id"], r["away_id"],
                  r["referee"], r["home_pens"], r["away_pens"], r["home_pen_goals"], r["away_pen_goals"],
                  r["home_goals"], r["away_goals"], r["home_box"], r["away_box"],
                  r["home_xg"], r["away_xg"]) for r in rows]


def upcoming(conn, league_ids, hours_ahead: float):
    q = ",".join("?" * len(league_ids))
    start = now_utc()
    return conn.execute(
        f"""SELECT f.*, l.name AS league_name, l.country AS league_country
            FROM fixtures f LEFT JOIN leagues l ON l.id=f.league_id
            WHERE f.status IN ('NS','TBD') AND f.kickoff >= ? AND f.kickoff <= ?
              AND f.league_id IN ({q})
            ORDER BY f.kickoff""",
        [iso(start), iso(start + timedelta(hours=hours_ahead))] + list(league_ids),
    ).fetchall()


def predict_rows(model: PenaltyModel, rows, goal_model=None, players=None) -> list[dict]:
    out = []
    for r in rows:
        ph = players.presence(r["home_id"], r["kickoff"]) if players else None
        pa = players.presence(r["away_id"], r["kickoff"]) if players else None
        p = model.predict(r["league_id"], r["home_id"], r["away_id"], r["referee"], ph, pa, r["kickoff"])
        p.factors["players"] = player_notes(model, r, ph, pa)
        g = goal_model.predict(r["league_id"], r["home_id"], r["away_id"]) if goal_model else None
        out.append({"row": r, "pred": p, "goals": g})
    out.sort(key=lambda x: x["pred"].prob, reverse=True)
    return out


# ------------------------------------------------------------------- picks
def save_picks(conn, preds, min_prob: float):
    for x in preds:
        p = x["pred"]
        if p.prob >= min_prob:
            conn.execute(
                "INSERT INTO picks(fixture_id,created_at,prob,fair_odds) VALUES(?,?,?,?) "
                "ON CONFLICT(fixture_id) DO UPDATE SET prob=excluded.prob, fair_odds=excluded.fair_odds",
                (x["row"]["id"], iso(now_utc()), p.prob, p.fair_odds),
            )
    conn.commit()


def picks_record(conn, days: int = 30) -> dict | None:
    rows = conn.execute(
        """SELECT p.prob, f.home_pens, f.away_pens FROM picks p JOIN fixtures f ON f.id=p.fixture_id
           WHERE f.events_state=1 AND f.kickoff >= ?""",
        (iso(now_utc() - timedelta(days=days)),),
    ).fetchall()
    if not rows:
        return None
    n = len(rows)
    hits = sum(1 for r in rows if (r["home_pens"] or 0) + (r["away_pens"] or 0) > 0)
    return {"n": n, "hits": hits, "hit_rate": hits / n, "avg_prob": sum(r["prob"] for r in rows) / n,
            "days": days}


# ------------------------------------------------------------- formatage
def _surname(name: str | None) -> str:
    if not name:
        return "?"
    return name.split(",")[0].strip()


def _short(name: str) -> str:
    parts = (name or "").split()
    return parts[-1].capitalize() if parts else "?"


def player_notes(model, r, ph, pa) -> str:
    """Ex. « 👤 Tireur Lyon : Lacazette 7/8 · obtient : Fofana (3) · Brest concède : Lees-Melou (2) »"""
    if getattr(model, "players", None) is None:
        return ""
    bits = []
    for team, name, present, opp_team, opp_present in ((r["home_id"], r["home_name"], ph, r["away_id"], pa),
                                                      (r["away_id"], r["away_name"], pa, r["home_id"], ph)):
        mt = model.main_taker(team, present)
        dr = model.top_player(model.drawn_by, team, present)
        sub = []
        if mt and mt[1] >= 1.5:
            sub.append(f"tireur {_short(mt[0])} {mt[2]:.0f}/{mt[1]:.0f}")
        if dr and dr[1] >= 1.5:
            sub.append(f"obtient {_short(dr[0])} ({dr[1]:.0f})")
        cc = model.top_player(model.conceded_by, opp_team, opp_present)
        if cc and cc[1] >= 1.5:
            sub.append(f"face à {_short(cc[0])} qui concède ({cc[1]:.0f})")
        if sub:
            bits.append(f"{html.escape(name, quote=False)} : " + ", ".join(sub))
    return " | ".join(bits)


def explain(x) -> str:
    r, p = x["row"], x["pred"]
    f = p.factors
    bits = []
    if p.referee_known:
        bits.append((abs(math.log(f["referee"])) + 0.01,
                     f"👨‍⚖️ {html.escape(_surname(r['referee']), quote=False)} ×{f['referee']:.2f}"
                     f" ({f['referee_pens']} pen. en {f['referee_matches']} m.)"))
    items = [
        (f["home_wins"], f"{r['home_name']} obtient"),
        (f["away_concedes"], f"{r['away_name']} concède"),
        (f["away_wins"], f"{r['away_name']} obtient"),
        (f["home_concedes"], f"{r['home_name']} concède"),
    ]
    for val, label in items:
        if abs(math.log(val)) >= 0.1:
            bits.append((abs(math.log(val)), f"{html.escape(label, quote=False)} ×{val:.2f}"))
    bits.sort(key=lambda b: b[0], reverse=True)
    txt = " · ".join(b[1] for b in bits[:3])
    if not p.referee_known:
        txt = (txt + " · " if txt else "") + "arbitre pas encore désigné"
    return txt


def format_telegram(preds, cfg, summary, record, n_matches: int, tz: ZoneInfo,
                    params_note: str | None = None) -> str:
    min_p, top_n = cfg["min_probability"], cfg["top_n"]
    today = datetime.now(tz)
    head = f"⚽ <b>Agent Penalty</b> — {JOURS[today.weekday()]} {today:%d/%m %H:%M}"
    above = [x for x in preds if x["pred"].prob >= min_p]
    lines = [head,
             f"{len(preds)} matchs à venir analysés · {len(above)} ≥ {min_p*100:.0f} % "
             f"· base : {n_matches} matchs terminés"]
    shown = above[:top_n]
    if not shown and preds:
        lines.append(f"\nAucun match au-dessus du seuil. Les 5 plus probables :")
        shown = preds[:5]
    blocks = ["\n".join(lines)]
    for i, x in enumerate(shown, 1):
        r, p = x["row"], x["pred"]
        ko = _dt(r["kickoff"]).astimezone(tz)
        warn = " ⚠️ peu de données" if p.low_data else ""
        blocks.append(
            f"{i}. <b>{html.escape(r['home_name'], quote=False)} – {html.escape(r['away_name'], quote=False)}</b>\n"
            f"   {html.escape(r['league_name'] or '', quote=False)} · {JOURS[ko.weekday()]} {ko:%H:%M}\n"
            f"   🎯 <b>{p.prob*100:.0f} %</b> · cote juste <b>{p.fair_odds:.2f}</b>"
            f" · moy. ligue {p.prob_league*100:.0f} %{warn}\n"
            f"   ⚽ Pen. marqué : {html.escape(r['home_name'], quote=False)} {p.prob_home_pen_goal*100:.0f} %"
            f" · {html.escape(r['away_name'], quote=False)} {p.prob_away_pen_goal*100:.0f} %\n"
            + (f"   🥅 Les 2 marquent {x['goals'].prob_btts*100:.0f} % · dom. marque "
               f"{x['goals'].prob_home_scores*100:.0f} % · ext. marque {x['goals'].prob_away_scores*100:.0f} %\n"
               if x.get("goals") else "")
            + f"   {explain(x)}"
            + (f"\n   👤 {p.factors['players']}" if p.factors.get("players") else "")
        )
    blocks += extra_sections(preds, cfg, tz)
    foot = ["💡 Ne joue que si la cote du bookmaker est <b>supérieure</b> à la cote juste."]
    if record:
        foot.append(
            f"📊 Bilan {record['days']} j : {record['n']} picks, penalty dans "
            f"{record['hit_rate']*100:.0f} % (prévu {record['avg_prob']*100:.0f} %)"
            f" → rentable si cote moy. > {1/record['hit_rate']:.2f}" if record["hits"] else
            f"📊 Bilan {record['days']} j : {record['n']} picks, aucun penalty."
        )
    if summary:
        s = f"🔄 Collecte : {summary.get('calls', 0)} requêtes"
        if summary.get("remaining") is not None:
            s += f", {summary['remaining']} restantes aujourd'hui"
        if summary.get("events_pending"):
            s += f", {summary['events_pending']} matchs encore à télécharger"
        foot.append(s)
        if summary.get("quota_hit"):
            foot.append("⏸️ Quota API du jour atteint : la collecte reprendra demain.")
        for w in summary.get("warnings", [])[:8]:
            foot.append(f"⚠️ {html.escape(w, quote=False)}")
    if params_note:
        foot.append(params_note)
    blocks.append("\n".join(foot))
    return "\n\n".join(blocks)


def team_pen_candidates(preds):
    """Une ligne par (match, équipe) : probabilité que CETTE équipe marque sur penalty."""
    out = []
    for x in preds:
        r, p = x["row"], x["pred"]
        out.append((p.prob_home_pen_goal, r["home_name"], r, x))
        out.append((p.prob_away_pen_goal, r["away_name"], r, x))
    return sorted(out, key=lambda t: t[0], reverse=True)


def extra_sections(preds, cfg, tz) -> list[str]:
    blocks = []
    n_team = int(cfg.get("top_n_team_penalty", 5))
    if preds and n_team:
        lines = ["⚽ <b>Équipe qui marque sur penalty</b> (meilleures chances)"]
        for prob, team, r, x in team_pen_candidates(preds)[:n_team]:
            ko = _dt(r["kickoff"]).astimezone(tz)
            lines.append(f"• <b>{html.escape(team, quote=False)}</b> {prob*100:.0f} % · cote juste {1/prob:.2f}"
                         f" — {html.escape(r['home_name'], quote=False)} – {html.escape(r['away_name'], quote=False)}"
                         f" ({JOURS[ko.weekday()]} {ko:%H:%M})")
        blocks.append("\n".join(lines))
    n_btts = int(cfg.get("top_n_btts", 5))
    with_goals = [x for x in preds if x.get("goals")]
    if with_goals and n_btts:
        best = sorted(with_goals, key=lambda x: x["goals"].prob_btts, reverse=True)[:n_btts]
        lines = ["🥅 <b>Les deux équipes marquent</b> (meilleures chances)"]
        for x in best:
            r, g = x["row"], x["goals"]
            ko = _dt(r["kickoff"]).astimezone(tz)
            lines.append(f"• {html.escape(r['home_name'], quote=False)} – {html.escape(r['away_name'], quote=False)}"
                         f" <b>{g.prob_btts*100:.0f} %</b> · cote juste {1/g.prob_btts:.2f}"
                         f" ({JOURS[ko.weekday()]} {ko:%H:%M})")
        blocks.append("\n".join(lines))
    return blocks


def write_files(preds, out_dir: str, tz: ZoneInfo, min_prob: float) -> tuple[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    day = datetime.now(tz).strftime("%Y-%m-%d")
    csv_path = os.path.join(out_dir, f"predictions-{day}.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["date", "heure", "ligue", "domicile", "exterieur", "arbitre",
                    "proba_penalty_%", "cote_juste", "proba_pen_domicile_%", "proba_pen_exterieur_%",
                    "moyenne_ligue_%", "facteur_arbitre", "dom_obtient", "dom_concede",
                    "ext_obtient", "ext_concede", "peu_de_donnees",
                    "proba_dom_marque_sur_penalty_%", "proba_ext_marque_sur_penalty_%",
                    "proba_dom_marque_%", "proba_ext_marque_%", "proba_les_2_marquent_%",
                    "cote_juste_les_2_marquent"])
        for x in preds:
            r, p, f = x["row"], x["pred"], x["pred"].factors
            ko = _dt(r["kickoff"]).astimezone(tz)
            w.writerow([ko.strftime("%d/%m/%Y"), ko.strftime("%H:%M"), r["league_name"],
                        r["home_name"], r["away_name"], r["referee"] or "",
                        f"{p.prob*100:.1f}", f"{p.fair_odds:.2f}", f"{p.prob_home*100:.1f}",
                        f"{p.prob_away*100:.1f}", f"{p.prob_league*100:.1f}",
                        f"{f['referee']:.2f}", f"{f['home_wins']:.2f}", f"{f['home_concedes']:.2f}",
                        f"{f['away_wins']:.2f}", f"{f['away_concedes']:.2f}",
                        "oui" if p.low_data else "",
                        f"{p.prob_home_pen_goal*100:.1f}", f"{p.prob_away_pen_goal*100:.1f}"]
                       + ([f"{x['goals'].prob_home_scores*100:.1f}", f"{x['goals'].prob_away_scores*100:.1f}",
                           f"{x['goals'].prob_btts*100:.1f}", f"{1/x['goals'].prob_btts:.2f}"]
                          if x.get("goals") else ["", "", "", ""]))
    md_path = os.path.join(out_dir, "latest.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(f"# Matchs à fort potentiel penalty — {day}\n\n")
        fh.write("| Match | Ligue | Coup d'envoi | Penalty | Cote juste | Pen. marqué dom / ext | 2 équipes marquent | Arbitre |\n"
                 "|---|---|---|---|---|---|---|---|\n")
        for x in preds:
            r, p = x["row"], x["pred"]
            if p.prob < min_prob:
                continue
            ko = _dt(r["kickoff"]).astimezone(tz)
            fh.write(f"| {r['home_name']} – {r['away_name']} | {r['league_name']} | "
                     f"{JOURS[ko.weekday()]} {ko:%d/%m %H:%M} | **{p.prob*100:.0f} %** | "
                     f"{p.fair_odds:.2f} | {p.prob_home_pen_goal*100:.0f} % / {p.prob_away_pen_goal*100:.0f} % | "
                     f"{(str(round(x['goals'].prob_btts*100)) + ' %') if x.get('goals') else '—'} | "
                     f"{_surname(r['referee']) if r['referee'] else '—'} |\n")
        fh.write(f"\nToutes les prédictions : `{os.path.basename(csv_path)}`\n")
    return csv_path, md_path
