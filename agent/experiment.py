"""Expérience « ce que chaque coefficient apporte ».

Pour chaque ajout (dans l'ordre), on règle son coefficient sur un échantillon
de semaines AVANT la période testée, on le garde s'il améliore la log-loss,
puis on mesure le modèle cumulé sur la période testée (ex. novembre).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .backtest import _dt, summarize, walk_forward
from .goals import GoalModel, fit_platt

STAGES_PEN = [
    ("Version actuelle", {}),
    ("+ présence dans la surface", {"box_gamma": [0.0, 0.5, 1.0]}),
    ("+ poids des saisons", {"prev_season_weight": [0.3, 0.5, 0.714, 1.0]}),
    ("+ ancienneté des matchs", {"half_life_days": [None, 365.0, 180.0, 90.0]}),
    ("+ effectif (continuité)", {"continuity_eta": [0.0, 1.0, 2.0]}),
    ("+ domicile / extérieur", {"venue_mix": [0.0, 0.5, 1.0]}),
    ("+ mois de la rencontre", {"month_tau": [0.0, 30.0, 100.0]}),
    ("+ écart de niveau", {"dominance_beta": [0.0, 0.5, 1.0, 1.5, 2.0, 3.0]}),
    ("+ xG", {"xg_gamma": [0.0, 0.5, 1.0]}),
]

STAGES_GOAL = [
    ("Version actuelle", {}),
    ("+ xG", {"xg_gamma": [0.0, 0.5, 1.0]}),
    ("+ domicile / extérieur", {"venue_mix": [0.0, 0.5, 1.0]}),
    ("+ ancienneté des matchs", {"half_life_days": [None, 180.0, 90.0]}),
    ("+ poids des saisons", {"prev_season_weight": [0.3, 0.5, 0.714, 1.0]}),
]


def _ll(p, y):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


# ------------------------------------------------------------------ penalties
def run_penalty(matches, base: dict, players, until: datetime, test_to: datetime,
                tune_days: int = 56, stages=STAGES_PEN, log=print) -> dict:
    pre = [m for m in matches if _dt(m.kickoff) < until]
    params = dict(base)
    table, notes = [], {}

    def tune_score(p):
        r = walk_forward(pre, p, test_days=tune_days, players=players)
        return r["logloss_model"] if r.get("ok") else float("inf")

    best_score = tune_score(params)
    for label, space in stages:
        for key, values in space.items():
            scores = {}
            for v in values:
                trial = dict(params, **{key: v})
                scores[v] = tune_score(trial)
                log(f"  [{label}] {key}={v} -> log-loss {scores[v]:.5f}")
            v_best = min(scores, key=scores.get)
            if scores[v_best] < best_score - 1e-6:
                params[key] = v_best
                best_score = scores[v_best]
            else:
                params.setdefault(key, values[0])
            notes[key] = scores
        res = walk_forward(matches, params, test_from=until, test_to=test_to, players=players)
        tp = (res.get("extra") or {}).get("team_pen_goal") or {}
        picks = {p["threshold"]: p for p in res.get("picks", [])}
        table.append({
            "stage": label, "params": dict(params), "tune_logloss": best_score,
            "skill": res.get("skill"), "logloss": res.get("logloss_model"),
            "top10": res.get("top10", {}).get("hit_rate"), "top10_pred": res.get("top10", {}).get("avg_prob"),
            "p33": picks.get(0.33), "p35": picks.get(0.35), "team_pen_skill": tp.get("skill"),
            "n": res.get("n"),
        })
        log(f"== {label} : novembre skill={res.get('skill'):+.4f} top10={table[-1]['top10']:.3f}")
    return {"table": table, "params": params, "notes": notes}


# ---------------------------------------------------------------------- buts
def goal_rows(matches, gp: dict, start: datetime, end: datetime, step_days: int = 7):
    ms = sorted((m for m in matches if m.home_goals is not None), key=lambda m: m.kickoff)
    rows_ts, rows_bt = [], []
    d, i0 = start, 0
    while d <= end:
        nxt = d + timedelta(days=step_days)
        while i0 < len(ms) and _dt(ms[i0].kickoff) < d:
            i0 += 1
        test = [m for m in ms[i0:] if _dt(m.kickoff) < min(nxt, end + timedelta(seconds=1))]
        if test:
            gm = GoalModel(**gp).fit(ms[:i0])
            for m in test:
                g = gm.predict(m.league_id, m.home_id, m.away_id)
                if g is None:
                    continue
                b, s = gm.base[m.league_id], gm.share[m.league_id]
                rows_ts.append((g.prob_home_scores, 1 - math.exp(-b * s), int(m.home_goals > 0)))
                rows_ts.append((g.prob_away_scores, 1 - math.exp(-b * (1 - s)), int(m.away_goals > 0)))
                rows_bt.append((g.prob_btts, g.prob_btts_league, int(m.home_goals > 0 and m.away_goals > 0)))
        d = nxt
    return rows_ts, rows_bt


def run_goals(matches, base: dict, until: datetime, test_to: datetime, tune_days: int = 56,
              stages=STAGES_GOAL, log=print) -> dict:
    t_start = until - timedelta(days=tune_days)
    params = {k: v for k, v in base.items() if k not in ("btts_a", "btts_b")}

    def score(p):
        ts, bt = goal_rows(matches, p, t_start, until - timedelta(seconds=1))
        n = len(ts) + len(bt)
        return sum(_ll(p_, y) for p_, _, y in ts + bt) / n if n else float("inf"), bt

    best, _ = score(params)
    table = []
    for label, space in stages:
        for key, values in space.items():
            scores = {v: score(dict(params, **{key: v}))[0] for v in values}
            for v, sc in scores.items():
                log(f"  [buts {label}] {key}={v} -> log-loss {sc:.5f}")
            v_best = min(scores, key=scores.get)
            if scores[v_best] < best - 1e-6:
                params[key] = v_best
                best = scores[v_best]
        _, bt_tune = score(params)
        a, b = fit_platt([(p, y) for p, _, y in bt_tune]) if len(bt_tune) > 200 else (0.0, 1.0)
        gp = dict(params, btts_a=a, btts_b=b)
        ts, bt = goal_rows(matches, gp, until, test_to)
        r_ts, r_bt = summarize(ts, (0.8, 0.85)), summarize(bt, (0.55, 0.6))
        table.append({"stage": label, "params": dict(gp), "tune_logloss": best,
                      "ts_skill": r_ts["skill"], "bt_skill": r_bt["skill"],
                      "ts_top10": r_ts["top10"]["hit_rate"], "bt_top10": r_bt["top10"]["hit_rate"],
                      "bt_top10_pred": r_bt["top10"]["avg_prob"]})
        log(f"== buts {label} : équipe marque {r_ts['skill']:+.4f} · 2 marquent {r_bt['skill']:+.4f}")
    return {"table": table, "params": table[-1]["params"]}


# ---------------------------------------------------------------- rapport
def _fmt_pick(p):
    return f"{p['n']} → {p['hit_rate']*100:.0f} %" if p else "—"


def format_markdown(pen: dict, goals: dict, period: str) -> str:
    out = [f"## Ce que chaque coefficient apporte — test sur {period}", "",
           "Chaque coefficient est réglé sur les 8 semaines précédant la période (sans voir la période), "
           "puis le modèle cumulé est mesuré sur la période.", "",
           "### Penalty dans le match", "",
           "| Étape | Coefficient retenu | Gain vs moyenne | 10 % + probables : réel (prévu) | Matchs ≥33 % | Matchs ≥35 % | Équipe marque sur pen. |",
           "|---|---|---|---|---|---|---|"]
    prev = {}
    for row in pen["table"]:
        changed = {k: v for k, v in row["params"].items() if prev.get(k, "∅") != v}
        prev = row["params"]
        ch = ", ".join(f"{k}={v}" for k, v in changed.items()) if row["stage"] != "Version actuelle" else "—"
        out.append(f"| {row['stage']} | {ch or 'inchangé'} | {row['skill']*100:+.2f} % | "
                   f"{row['top10']*100:.0f} % ({row['top10_pred']*100:.0f} %) | {_fmt_pick(row['p33'])} | "
                   f"{_fmt_pick(row['p35'])} | {(row['team_pen_skill'] or 0)*100:+.2f} % |")
    out += ["", "### Buts (l'équipe marque / les deux marquent)", "",
            "| Étape | Coefficient retenu | L'équipe marque : gain | Les 2 marquent : gain | 2 marquent, 10 % + probables : réel (prévu) |",
            "|---|---|---|---|---|"]
    prev = {}
    for row in goals["table"]:
        changed = {k: v for k, v in row["params"].items() if k not in ("btts_a", "btts_b") and prev.get(k, "∅") != v}
        prev = row["params"]
        ch = ", ".join(f"{k}={v}" for k, v in changed.items()) if row["stage"] != "Version actuelle" else "—"
        out.append(f"| {row['stage']} | {ch or 'inchangé'} | {row['ts_skill']*100:+.2f} % | {row['bt_skill']*100:+.2f} % | "
                   f"{row['bt_top10']*100:.0f} % ({row['bt_top10_pred']*100:.0f} %) |")
    notes = pen.get("notes", {}).get("prev_season_weight")
    if notes:
        out += ["", "### Poids de la saison dernière (log-loss sur les 8 semaines avant la période, plus bas = mieux)", ""]
        for v, sc in notes.items():
            label = {0.714: " (ta proposition : 1 vs 1,4)", 0.5: " (1 vs 2)", 1.0: " (même poids)", 0.3: ""}.get(v, "")
            out.append(f"- saison dernière = {v}{label} : {sc:.5f}")
    out += ["", f"**Réglages finaux penalties** : `{pen['params']}`", "",
            f"**Réglages finaux buts** : `{goals['params']}`"]
    return "\n".join(out)
