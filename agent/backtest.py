"""Backtest « walk-forward » : chaque semaine, on entraîne le modèle
uniquement sur les matchs passés, puis on prédit la semaine suivante.
On compare au modèle naïf « taux moyen de la ligue » pour vérifier que
l'agent apporte vraiment quelque chose."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from .model import PenaltyModel


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def walk_forward(matches, model_kwargs=None, warmup_days: int = 35, step_days: int = 7,
                 test_days: int | None = None, test_from: datetime | None = None,
                 test_to: datetime | None = None, keep_rows: bool = False,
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
    d = start
    i0 = 0
    while d <= end:
        nxt = d + timedelta(days=step_days)
        while i0 < len(ms) and _dt(ms[i0].kickoff) < d:
            i0 += 1
        train = ms[:i0]
        test = [m for m in ms[i0:] if _dt(m.kickoff) < min(nxt, end + timedelta(seconds=1))]
        if train and test:
            model = PenaltyModel(**model_kwargs).fit(train)
            for m in test:
                if m.league_id not in model.base:
                    continue
                p = model.predict(m.league_id, m.home_id, m.away_id, m.referee).prob
                pb = model.league_prob(m.league_id)
                rows.append((p, pb, 1 if (m.home_pens + m.away_pens) > 0 else 0, m))
        d = nxt
    if not rows:
        return {"ok": False, "reason": "Aucune prédiction produite."}
    res = summarize(rows, thresholds)
    if keep_rows:
        res["rows"] = rows
    return res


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


def tune(matches, grid=None, test_days: int = 120, step_days: int = 7, until: datetime | None = None) -> dict:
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
        params = dict(zip(keys, values))
        res = walk_forward(matches, params, step_days=step_days, test_days=test_days)
        if not res.get("ok"):
            return {"ok": False, "reason": res.get("reason")}
        if best is None or res["logloss_model"] < best[1]["logloss_model"]:
            best = (params, res)
    params, res = best
    return {"ok": True, "params": params, "result": res}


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
