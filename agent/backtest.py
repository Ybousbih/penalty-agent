"""Backtest « walk-forward » : chaque semaine, on entraîne le modèle
uniquement sur les matchs passés, puis on prédit la semaine suivante.
On compare au modèle naïf « taux moyen de la ligue » pour vérifier que
l'agent apporte vraiment quelque chose."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .goals import GoalModel
from .model import PenaltyModel


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def walk_forward(matches, model_kwargs=None, warmup_days: int = 35, step_days: int = 7,
                 test_days: int | None = None, test_from: datetime | None = None,
                 test_to: datetime | None = None, keep_rows: bool = False, goal_kwargs=None,
                 players=None,
                 thresholds=(0.30, 0.33, 0.35, 0.38, 0.40, 0.45)) -> dict:
    model_kwargs = model_kwargs or {}
    ms = sorted(matches, key=lambda m: m.kickoff)
    if len(ms) < 200:
        return {"ok": False, "reason": f"Pas assez de matchs ({len(ms)}) pour un backtest fiable."}
    start = _dt(ms[0].kickoff) + timedelta(days=warmup_days)
    end = _dt(ms[-1].kickoff)
    if test_days:
        start = max(start, end - timedelta(days=test_days))
    if test_from:
        start = test_from
    if test_to:
        end = min(end, test_to)
    rows = []  # (p_model, p_base, y)
    extra = {"team_pen_goal": [], "team_scores": [], "btts": []}
    d = start
    i0 = 0
    while d <= end:
        nxt = d + timedelta(days=step_days)
        while i0 < len(ms) and _dt(ms[i0].kickoff) < d:
            i0 += 1
        train = ms[:i0]
        test = [m for m in ms[i0:] if _dt(m.kickoff) < min(nxt, end + timedelta(seconds=1))]
        if train and test:
            model = PenaltyModel(**model_kwargs).fit(train, players)
            gm = GoalModel(**(goal_kwargs or {})).fit(train)
            for m in test:
                if m.league_id not in model.base:
                    continue
                pres_h = players.presence(m.home_id, m.kickoff) if players else None
                pres_a = players.presence(m.away_id, m.kickoff) if players else None
                pr = model.predict(m.league_id, m.home_id, m.away_id, m.referee, pres_h, pres_a, m.kickoff)
                pb = model.league_prob(m.league_id)
                rows.append((pr.prob, pb, 1 if (m.home_pens + m.away_pens) > 0 else 0, m))
                if m.home_pen_goals is not None:
                    b, sh = model.base[m.league_id], model.share[m.league_id]
                    for pp, base_lam, yy, side in (
                            (pr.prob_home_pen_goal, b * sh, m.home_pen_goals, "home"),
                            (pr.prob_away_pen_goal, b * (1 - sh), m.away_pen_goals, "away")):
                        extra["team_pen_goal"].append((pp, 1 - math.exp(-base_lam * model.conv_global),
                                                       1 if yy > 0 else 0, (m, side)))
                g = gm.predict(m.league_id, m.home_id, m.away_id) if m.home_goals is not None else None
                if g is not None:
                    gb, gs = gm.base[m.league_id], gm.share[m.league_id]
                    extra["btts"].append((g.prob_btts, g.prob_btts_league,
                                          1 if (m.home_goals > 0 and m.away_goals > 0) else 0, m))
                    extra["team_scores"].append((g.prob_home_scores, 1 - math.exp(-gb * gs),
                                                 1 if m.home_goals > 0 else 0, (m, "home")))
                    extra["team_scores"].append((g.prob_away_scores, 1 - math.exp(-gb * (1 - gs)),
                                                 1 if m.away_goals > 0 else 0, (m, "away")))
        d = nxt
    if not rows:
        return {"ok": False, "reason": "Aucune prédiction produite."}
    res = summarize(rows, thresholds)
    if keep_rows:
        res["rows"] = rows
        res["extra_rows"] = extra
    res["extra"] = {
        k: summarize(v, EXTRA_THRESHOLDS[k]) for k, v in extra.items() if len(v) >= 50
    }
    return res


EXTRA_THRESHOLDS = {
    "team_pen_goal": (0.15, 0.20, 0.25, 0.30),
    "team_scores": (0.70, 0.75, 0.80, 0.85),
    "btts": (0.50, 0.55, 0.60, 0.65, 0.70),
}
EXTRA_TITLES = {
    "team_pen_goal": "⚽ Équipe qui marque sur penalty",
    "team_scores": "🎯 L'équipe marque (au moins 1 but)",
    "btts": "🥅 Les deux équipes marquent",
}


def summarize(rows, thresholds) -> dict:
    n = len(rows)
    eps = 1e-6
    rows = [r[:3] for r in rows]
    brier_m = sum((p - y) ** 2 for p, _, y in rows) / n
    brier_b = sum((pb - y) ** 2 for _, pb, y in rows) / n
    ll_m = -sum(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)) for p, _, y in rows) / n
    ll_b = -sum(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)) for _, p, y in rows) / n
    buckets = [(0, .2), (.2, .3), (.3, .4), (.4, .5), (.5, 1.01)]
    calib = []
    for lo, hi in buckets:
        sel = [(p, y) for p, _, y in rows if lo <= p < hi]
        if sel:
            calib.append({
                "range": f"{int(lo*100)}-{min(int(hi*100), 100)} %",
                "n": len(sel),
                "predicted": sum(p for p, _ in sel) / len(sel),
                "observed": sum(y for _, y in sel) / len(sel),
            })
    picks = []
    for t in thresholds:
        sel = [(p, y) for p, _, y in rows if p >= t]
        if sel:
            hit = sum(y for _, y in sel) / len(sel)
            picks.append({
                "threshold": t, "n": len(sel), "hit_rate": hit,
                "avg_prob": sum(p for p, _ in sel) / len(sel),
                "breakeven_odds": (1 / hit) if hit else float("inf"),
            })
    lift_top = sorted(rows, key=lambda r: r[0], reverse=True)[: max(1, n // 10)]
    return {
        "ok": True, "n": n,
        "top10": {"n": len(lift_top), "avg_prob": sum(r[0] for r in lift_top) / len(lift_top),
                  "hit_rate": sum(r[2] for r in lift_top) / len(lift_top)},
        "base_rate": sum(y for *_, y in rows) / n,
        "brier_model": brier_m, "brier_league": brier_b,
        "skill": 1 - brier_m / brier_b if brier_b else 0.0,
        "logloss_model": ll_m, "logloss_league": ll_b,
        "calibration": calib, "picks": picks,
    }


DEFAULT_GRID = {
    "team_prior": [10.0, 25.0, 60.0],
    "referee_prior": [10.0, 25.0, 60.0],
    "prev_season_weight": [0.5, 1.0],
    "shrink": [0.8, 1.0, 1.25],
}


FEATURE_GRID = {
    "team_prior": [25.0, 60.0, 120.0],
    "box_gamma": [0.0, 0.5, 1.0, 1.5],
    "player_kappa": [0.0, 0.4, 0.8],
}


def tune(matches, grid=None, test_days: int = 120, step_days: int = 7, until: datetime | None = None,
         base: dict | None = None, players=None) -> dict:
    """Teste plusieurs réglages sur les derniers mois et garde le meilleur
    (log-loss la plus basse). `until` : n'utilise que les matchs d'avant
    cette date (pour tester ensuite une période sans tricher)."""
    import itertools
    grid = grid or DEFAULT_GRID
    if until:
        matches = [m for m in matches if _dt(m.kickoff) < until]
    keys = list(grid)
    best = None
    for values in itertools.product(*(grid[k] for k in keys)):
        params = dict(base or {}, **dict(zip(keys, values)))
        res = walk_forward(matches, params, step_days=step_days, test_days=test_days, players=players)
        if not res.get("ok"):
            return {"ok": False, "reason": res.get("reason")}
        if best is None or res["logloss_model"] < best[1]["logloss_model"]:
            best = (params, res)
    params, res = best
    return {"ok": True, "params": params, "result": res}


GOAL_GRID = {"team_prior": [12.0, 30.0, 60.0, 120.0], "shrink": [0.5, 0.75, 1.0]}


def tune_goals(matches, test_days: int = 120, step_days: int = 14, until: datetime | None = None) -> dict:
    """Auto-réglage du modèle de buts (log-loss « l'équipe marque » + « les 2 marquent »)."""
    import itertools
    from .goals import GoalModel
    if until:
        matches = [m for m in matches if _dt(m.kickoff) < until]
    ms = sorted((m for m in matches if m.home_goals is not None), key=lambda m: m.kickoff)
    if len(ms) < 500:
        return {"ok": False, "reason": "pas assez de scores"}
    end = _dt(ms[-1].kickoff)
    start = end - timedelta(days=test_days)
    eps = 1e-6

    def ll(p, y):
        return -(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)))

    best = None
    for tp, sh in itertools.product(GOAL_GRID["team_prior"], GOAL_GRID["shrink"]):
        loss = n = 0
        pairs = []
        d, i0 = start, 0
        while d <= end:
            nxt = d + timedelta(days=step_days)
            while i0 < len(ms) and _dt(ms[i0].kickoff) < d:
                i0 += 1
            test = [m for m in ms[i0:] if _dt(m.kickoff) < nxt]
            if test:
                gm = GoalModel(team_prior=tp, shrink=sh).fit(ms[:i0])
                for m in test:
                    g = gm.predict(m.league_id, m.home_id, m.away_id)
                    if g is None:
                        continue
                    yb = int(m.home_goals > 0 and m.away_goals > 0)
                    loss += ll(g.prob_btts, yb)
                    pairs.append((g.prob_btts, yb))
                    loss += ll(g.prob_home_scores, int(m.home_goals > 0)) + ll(g.prob_away_scores, int(m.away_goals > 0))
                    n += 1
            d = nxt
        if n and (best is None or loss / n < best[1]):
            best = ({"team_prior": tp, "shrink": sh}, loss / n, pairs)
    from .goals import fit_platt
    a, b = fit_platt(best[2])
    params = dict(best[0], btts_a=round(a, 4), btts_b=round(b, 4))
    return {"ok": True, "params": params, "loss": best[1]}


def format_extra(res: dict) -> str:
    out = []
    for key, r in (res.get("extra") or {}).items():
        if not r.get("ok"):
            continue
        lines = [f"<b>{EXTRA_TITLES[key]}</b> ({r['n']} prédictions)",
                 f"Réalisé dans {r['base_rate']*100:.0f} % des cas · gain vs moyenne : {r['skill']*100:+.1f} %",
                 f"10 % les plus probables : réalisé {r['top10']['hit_rate']*100:.0f} % "
                 f"(prévu {r['top10']['avg_prob']*100:.0f} %)"]
        for c in r["calibration"]:
            lines.append(f"• prévu {c['range']} : {c['predicted']*100:.0f} % → {c['observed']*100:.0f} % ({c['n']})")
        for p in r["picks"]:
            be = f"rentable si cote moy. > {p['breakeven_odds']:.2f}" if p["hit_rate"] else "jamais rentable"
            small = " (petit échantillon)" if p["n"] < 30 else ""
            lines.append(f"• ≥{p['threshold']*100:.0f} % : {p['n']} paris, réussite {p['hit_rate']*100:.0f} % → {be}{small}")
        out.append("\n".join(lines))
    return "\n\n".join(out)


def format_report(res: dict) -> str:
    if not res.get("ok"):
        return f"Backtest impossible : {res.get('reason')}"
    lines = [
        f"📈 <b>Backtest</b> ({res['n']} matchs prédits à l'aveugle)",
        f"Penalty dans {res['base_rate']*100:.0f} % des matchs.",
        f"Gain de précision vs « moyenne de la ligue » : {res['skill']*100:+.1f} % (Brier)",
        f"10 % des matchs jugés les plus probables : penalty dans {res['top10']['hit_rate']*100:.0f} % "
        f"(prévu {res['top10']['avg_prob']*100:.0f} %, {res['top10']['n']} matchs)",
        "",
        "<b>Calibration</b> (prévu → réel)",
    ]
    for c in res["calibration"]:
        lines.append(f"• {c['range']} : {c['predicted']*100:.0f} % → {c['observed']*100:.0f} % ({c['n']} matchs)")
    lines += ["", "<b>Si tu avais joué tous les matchs au-dessus du seuil</b>"]
    for p in res["picks"]:
        be = f"rentable si cote moyenne > {p['breakeven_odds']:.2f}" if p["hit_rate"] else "jamais rentable"
        small = " (échantillon trop petit)" if p["n"] < 30 else ""
        lines.append(
            f"• ≥{p['threshold']*100:.0f} % : {p['n']} matchs, penalty dans {p['hit_rate']*100:.0f} % "
            f"→ {be}{small}"
        )
    return "\n".join(lines)
