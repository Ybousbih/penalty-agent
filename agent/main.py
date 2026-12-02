"""Point d'entrée : python -m agent <commande>

  run          collecte + prédictions + envoi Telegram (exécution quotidienne)
  backtest     vérifie le modèle sur le passé (--tune : auto-réglage)
  status       quota API restant
  telegram-id  affiche ton chat_id Telegram (après avoir écrit à ton bot)
"""
from __future__ import annotations

import argparse
import html
import json
import logging
import os
import sys
from zoneinfo import ZoneInfo

import yaml

from .api import ApiFootball
from .backtest import format_extra, format_report, tune, tune_goals, walk_forward
from .goals import GoalModel
from .players import PlayerData
from datetime import datetime, timedelta, timezone

from .collect import run_sync
from .db import connect
from .espn import Espn, run_sync_espn
from .model import PenaltyModel
from .notify import find_chat_ids, send_telegram
from .report import (format_telegram, load_matches, picks_record, predict_rows, save_picks,
                     upcoming, write_files)

log = logging.getLogger("agent")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config() -> dict:
    path = os.environ.get("PENALTY_CONFIG", os.path.join(ROOT, "config.yaml"))
    with open(path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    cfg.setdefault("timezone", "Europe/Paris")
    cfg.setdefault("hours_ahead", 36)
    cfg.setdefault("min_probability", 0.40)
    cfg.setdefault("top_n", 15)
    cfg.setdefault("api", {})
    cfg.setdefault("source", "auto")
    cfg["source"] = resolve_source(cfg["source"])
    return cfg


def resolve_source(source: str) -> str:
    """auto : API-Football si la clé donne accès aux saisons actuelles
    (plan payant), sinon ESPN (gratuit) + arbitres football-data.org."""
    if source != "auto":
        return source
    key = os.environ.get("API_FOOTBALL_KEY", "")
    if key:
        try:
            st = ApiFootball(key).status()
            plan = ((st.get("subscription") or {}).get("plan") or "").lower()
            if plan and plan != "free":
                log.info("Source : API-Football (plan %s)", plan)
                return "api-football"
            log.info("API-Football en plan gratuit (saisons 2022-2024 seulement) : source ESPN utilisée")
        except Exception as e:
            log.warning("API-Football indisponible (%s) : source ESPN utilisée", e)
    return "espn"


def league_keys(cfg) -> list[str]:
    field = "espn" if cfg["source"] == "espn" else "api_football"
    return [str(l[field]) for l in cfg["leagues"] if l.get(field)]


def sync(cfg, conn) -> dict:
    if cfg["source"] == "espn":
        return run_sync_espn(Espn(workers=int(cfg.get("espn_workers", 8))), conn, cfg["leagues"],
                             football_data_key=os.environ.get("FOOTBALL_DATA_KEY") or None)
    return run_sync(make_api(cfg), conn, cfg["leagues"])


SUBS_PATH = os.path.join(ROOT, "abonnes", "abonnes.json")
LAST_MSG = os.path.join(ROOT, "reports", "dernier-message.txt")
SENT_MARK = os.path.join(ROOT, "reports", "dernier-envoi.txt")


def already_sent_today(tz) -> bool:
    """Évite d'envoyer deux fois les pronostics le même jour (lancements en double)."""
    if os.environ.get("FORCE_SEND") == "1":
        return False
    try:
        with open(SENT_MARK, encoding="utf-8") as fh:
            return fh.read().strip() == datetime.now(tz).strftime("%Y-%m-%d")
    except OSError:
        return False


def read_last_message():
    try:
        with open(LAST_MSG, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def broadcast(text: str, subscribers: bool = True):
    """Envoie au propriétaire (TELEGRAM_CHAT_ID, plusieurs possibles séparés par des virgules,
    ou un canal @nom) et, si demandé, à tous les abonnés du bot."""
    from .subscribers import Subscribers, owner_ids, send
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        log.info("Telegram non configuré : message affiché ci-dessous seulement.")
        return
    targets = list(dict.fromkeys(owner_ids() + (Subscribers(SUBS_PATH).chat_ids if subscribers else [])))
    ok = sum(send(token, cid, text) for cid in targets)
    log.info("Message Telegram envoyé à %d / %d destinataires", ok, len(targets))


def paths(cfg=None):
    data = os.environ.get("PENALTY_DATA", os.path.join(ROOT, "data"))
    src = (cfg or {}).get("source", "espn").replace("-", "")
    return {
        "db": os.path.join(data, f"penalty-{src}.db"),
        "params": os.path.join(data, f"params-{src}.json"),
        "reports": os.environ.get("PENALTY_REPORTS", os.path.join(ROOT, "reports")),
    }


def load_goal_params(cfg, path) -> dict:
    out = dict(cfg.get("goal_model") or {})
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            out.update(json.load(fh).get("goals") or {})
    return out


def save_params(path, **parts):
    d = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    d.update(parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=2)


def load_params(path) -> tuple[dict, str | None]:
    if not os.path.exists(path):
        return {}, None
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    note = None
    if d.get("skill") is not None and d["skill"] <= 0:
        note = ("⚠️ Au dernier backtest, le modèle ne battait pas la simple moyenne de la ligue : "
                "prudence, considère les % comme indicatifs.")
    return d.get("params", {}), note


def make_api(cfg) -> ApiFootball:
    api_cfg = cfg.get("api", {})
    api = ApiFootball(
        os.environ.get("API_FOOTBALL_KEY", ""),
        daily_reserve=int(api_cfg.get("daily_reserve", 3)),
        min_interval=float(api_cfg.get("min_interval", 0.25)),
    )
    try:
        st = api.status()
        plan = ((st.get("subscription") or {}).get("plan") or "").lower()
        if plan == "free":
            api.min_interval = max(api.min_interval, 6.5)
        log.info("Plan API : %s — %s requêtes restantes aujourd'hui", plan or "?", api.remaining_day)
    except Exception as e:  # /status indisponible : on continue quand même
        log.warning("Impossible de lire le statut API : %s", e)
    return api


def step_summary(text: str):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def cmd_run(args) -> int:
    cfg = load_config()
    p = paths(cfg)
    tz = ZoneInfo(cfg["timezone"])
    conn = connect(p["db"])
    ids = league_keys(cfg)
    summary = None
    if not args.no_sync:
        summary = sync(cfg, conn)
        log.info("Collecte : %s", {k: v for k, v in summary.items() if k != "leagues"})
    matches = load_matches(conn, ids)
    params, note = load_params(p["params"])
    rows = upcoming(conn, ids, cfg["hours_ahead"])
    if len(matches) < 50:
        text = (f"⚽ <b>Agent Penalty</b>\nConstitution de la base en cours : {len(matches)} matchs "
                f"terminés analysés pour l'instant. Les pronostics arrivent dès qu'il y a assez de données.")
        if summary:
            text += (f"\n🔄 {summary.get('calls', 0)} requêtes · {summary.get('events_pending', 0)} "
                     f"matchs encore à télécharger" + (" · quota du jour atteint" if summary.get("quota_hit") else ""))
            for w in summary.get("warnings", [])[:8]:
                text += f"\n⚠️ {html.escape(w, quote=False)}"
        preds = []
    else:
        kwargs = dict(cfg.get("model") or {})
        kwargs.update(params)  # réglages issus du dernier auto-réglage, s'il existe
        players = PlayerData.load(conn, ids)
        model = PenaltyModel(**kwargs).fit(matches, players)
        goal_model = GoalModel(**load_goal_params(cfg, p["params"])).fit(matches)
        preds = predict_rows(model, rows, goal_model, players)
        save_picks(conn, preds, cfg["min_probability"])
        text = format_telegram(preds, cfg, summary, picks_record(conn), len(matches), tz, note)
        csv_path, md_path = write_files(preds, p["reports"], tz, cfg["min_probability"])
        with open(md_path, encoding="utf-8") as fh:
            step_summary(fh.read())
    print(text)
    if preds:
        os.makedirs(os.path.dirname(LAST_MSG), exist_ok=True)
        with open(LAST_MSG, "w", encoding="utf-8") as fh:
            fh.write(text)
    if not args.no_telegram and preds and already_sent_today(tz):
        log.info("Pronostics déjà envoyés aujourd'hui : pas de second envoi.")
    elif not args.no_telegram:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        if token:
            from .subscribers import Subscribers
            subs = Subscribers(SUBS_PATH)
            st = subs.poll(token, None)  # nouveaux abonnés reçoivent le message ci-dessous
            subs.save()
            log.info("Abonnés : %d (+%d / -%d)", len(subs.chat_ids), st["new"], st["left"])
        broadcast(text)
        if preds and token:
            with open(SENT_MARK, "w", encoding="utf-8") as fh:
                fh.write(datetime.now(tz).strftime("%Y-%m-%d"))
    return 0


def cmd_bot(args) -> int:
    """Répond aux nouveaux messages du bot (/start, /stop, /pronos)."""
    from .subscribers import Subscribers, _call
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if tok:
        me = _call(tok, "getMe")
        hook = _call(tok, "getWebhookInfo")
        log.info("Bot : %s · webhook : %s", (me.get("result") or {}).get("username") or me.get("description"),
                 (hook.get("result") or {}).get("url") or "aucun")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        print("TELEGRAM_BOT_TOKEN manquant")
        return 1
    subs = Subscribers(SUBS_PATH)
    st = subs.poll(token, read_last_message())
    subs.save()
    print(f"Abonnés : {len(subs.chat_ids)} (+{st['new']} / -{st['left']})")
    return 0


def _parse_day(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def cmd_backtest(args) -> int:
    cfg = load_config()
    p = paths(cfg)
    conn = connect(p["db"])
    matches = load_matches(conn, league_keys(cfg))
    if args.tune:
        until = _parse_day(args.until) if args.until else None
        text = ""
        if args.what in ("all", "penalty", "features"):
            from .backtest import FEATURE_GRID
            if args.what == "features":  # facteurs surface + joueurs, autres réglages conservés
                base = dict(cfg.get("model") or {})
                base.update(load_params(p["params"])[0])
                res = tune(matches, grid=FEATURE_GRID, test_days=args.days, until=until, base=base,
                           players=PlayerData.load(conn, league_keys(cfg)))
            else:
                res = tune(matches, test_days=args.days, until=until)
            if not res["ok"]:
                text = f"Backtest impossible : {res['reason']}"
            else:
                save_params(p["params"], params=res["params"], skill=res["result"]["skill"], n=res["result"]["n"])
                text = format_report(res["result"]) + f"\n\n⚙️ Réglages retenus : {res['params']}"
                if until:
                    text = text.replace("<b>Backtest</b>", f"<b>Auto-réglage (matchs avant le {args.until})</b>", 1)
        if args.what in ("all", "goals") and args.what != "features":
            g = tune_goals(matches, test_days=args.days, until=until)
            if g["ok"]:
                save_params(p["params"], goals=g["params"])
                text += f"\n\n⚙️ Modèle de buts — réglages retenus : {g['params']}"
    else:
        params = dict(cfg.get("model") or {})
        params.update(load_params(p["params"])[0])
        t_from = _parse_day(args.date_from) if args.date_from else None
        t_to = _parse_day(args.date_to) + timedelta(days=1, seconds=-1) if args.date_to else None
        players = PlayerData.load(conn, league_keys(cfg))
        res = walk_forward(matches, params, test_days=None if t_from else args.days,
                           test_from=t_from, test_to=t_to, keep_rows=True,
                           goal_kwargs=load_goal_params(cfg, p["params"]), players=players)
        compare_txt = ""
        if args.compare and res.get("ok"):
            old = {k: v for k, v in params.items() if k not in ("box_gamma", "player_kappa")}
            r0 = walk_forward(matches, old, test_from=t_from, test_to=t_to,
                              goal_kwargs=load_goal_params(cfg, p["params"]))
            compare_txt = format_compare(r0, res, params)
        title = f" du {args.date_from} au {args.date_to}" if t_from else ""
        text = format_report(res).replace("<b>Backtest</b>", f"<b>Backtest{title}</b>", 1)
        if compare_txt:
            text = compare_txt + "\n\n" + text
        if res.get("ok"):
            if res.get("extra"):
                text += "\n\n" + format_extra(res)
            text += "\n\n" + per_league_report(conn, res["rows"])
            text += "\n\n" + top_picks_report(conn, res["rows"], cfg, args.top)
            text += "\n\n" + top_extra_report(conn, res.get("extra_rows") or {}, cfg, args.top)
            if args.csv:
                write_backtest_csv(conn, res["rows"], args.csv, cfg)
    print(text)
    step_summary(text.replace("<b>", "**").replace("</b>", "**"))
    if not args.no_telegram:
        broadcast(text, subscribers=False)
    return 0


def format_compare(r0, r1, params) -> str:
    def line(label, a, b, pct=True):
        f = (lambda v: f"{v*100:.1f} %") if pct else (lambda v: f"{v:.4f}")
        return f"• {label} : {f(a)} → <b>{f(b)}</b>"
    lines = ["🔬 <b>Avant / après (surface + joueurs)</b>",
             f"Réglages : surface γ={params.get('box_gamma', 0)}, joueurs κ={params.get('player_kappa', 0)}, "
             f"lissage équipes={params.get('team_prior')}",
             line("Gain vs moyenne de la ligue (Brier)", r0["skill"], r1["skill"]),
             line("10 % les plus probables : penalty réel", r0["top10"]["hit_rate"], r1["top10"]["hit_rate"])]
    p0 = {p["threshold"]: p for p in r0["picks"]}
    for p in r1["picks"]:
        if p["threshold"] in (0.33, 0.35) and p["threshold"] in p0:
            a = p0[p["threshold"]]
            lines.append(f"• Matchs ≥{p['threshold']*100:.0f} % : {a['n']} matchs à {a['hit_rate']*100:.0f} % → "
                         f"<b>{p['n']} matchs à {p['hit_rate']*100:.0f} %</b>")
    e0, e1 = (r0.get("extra") or {}).get("team_pen_goal"), (r1.get("extra") or {}).get("team_pen_goal")
    if e0 and e1:
        lines.append(line("Équipe qui marque sur penalty, gain vs moyenne", e0["skill"], e1["skill"]))
    return "\n".join(lines)


def _names(conn, fid):
    return conn.execute(
        "SELECT f.home_name, f.away_name, f.kickoff, f.referee, f.home_pens, f.away_pens, "
        "COALESCE(l.name, f.league_id) AS league FROM fixtures f LEFT JOIN leagues l ON l.id=f.league_id "
        "WHERE f.id=?", (fid,)).fetchone()


def per_league_report(conn, rows) -> str:
    from collections import defaultdict
    agg = defaultdict(lambda: [0, 0.0, 0])
    for p, _, y, m in rows:
        a = agg[m.league_id]
        a[0] += 1; a[1] += p; a[2] += y
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM leagues")}
    lines = ["<b>Par championnat</b> (prévu → réel, nb matchs)"]
    for lid, (n, sp, sy) in sorted(agg.items(), key=lambda kv: -kv[1][0]):
        lines.append(f"• {html.escape(str(names.get(lid, lid)), quote=False)} : "
                     f"{sp/n*100:.0f} % → {sy/n*100:.0f} % ({n})")
    return "\n".join(lines)


def top_picks_report(conn, rows, cfg, top: int) -> str:
    tz = ZoneInfo(cfg["timezone"])
    best = sorted(rows, key=lambda r: r[0], reverse=True)[:top]
    hits = sum(r[2] for r in best)
    lines = [f"<b>Les {len(best)} matchs les plus probables</b> : penalty dans {hits}/{len(best)}"]
    for p, _, y, m in best:
        r = _names(conn, m.fixture_id)
        ko = datetime.fromisoformat(r["kickoff"]).astimezone(tz)
        mark = "✅" if y else "❌"
        lines.append(f"{mark} {p*100:.0f} % · {ko:%d/%m} {html.escape(r['home_name'], quote=False)} – "
                     f"{html.escape(r['away_name'], quote=False)} ({html.escape(str(r['league']), quote=False)})"
                     f" · {m.home_pens}-{m.away_pens} pen.")
    return "\n".join(lines)


def top_extra_report(conn, extra, cfg, top: int) -> str:
    tz = ZoneInfo(cfg["timezone"])
    out = []
    tp = sorted(extra.get("team_pen_goal") or [], key=lambda r: r[0], reverse=True)[:top]
    if tp:
        lines = [f"<b>⚽ Les {len(tp)} équipes jugées les plus susceptibles de marquer sur penalty</b> : "
                 f"réussi {sum(r[2] for r in tp)}/{len(tp)}"]
        for p, _, y, (m, side) in tp:
            r = _names(conn, m.fixture_id)
            ko = datetime.fromisoformat(r["kickoff"]).astimezone(tz)
            team = r["home_name"] if side == "home" else r["away_name"]
            lines.append(f"{'✅' if y else '❌'} {p*100:.0f} % · {ko:%d/%m} <b>{html.escape(team, quote=False)}</b>"
                         f" ({html.escape(r['home_name'], quote=False)} – {html.escape(r['away_name'], quote=False)})")
        out.append("\n".join(lines))
    bt = sorted(extra.get("btts") or [], key=lambda r: r[0], reverse=True)[:top]
    if bt:
        lines = [f"<b>🥅 Les {len(bt)} matchs jugés les plus probables pour « les deux équipes marquent »</b> : "
                 f"réussi {sum(r[2] for r in bt)}/{len(bt)}"]
        for p, _, y, m in bt:
            r = _names(conn, m.fixture_id)
            ko = datetime.fromisoformat(r["kickoff"]).astimezone(tz)
            lines.append(f"{'✅' if y else '❌'} {p*100:.0f} % · {ko:%d/%m} {html.escape(r['home_name'], quote=False)} – "
                         f"{html.escape(r['away_name'], quote=False)} · {m.home_goals}-{m.away_goals}")
        out.append("\n".join(lines))
    return "\n\n".join(out)


def write_backtest_csv(conn, rows, path, cfg):
    import csv
    tz = ZoneInfo(cfg["timezone"])
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["date", "ligue", "domicile", "exterieur", "arbitre", "proba_%", "cote_juste",
                    "moyenne_ligue_%", "penalties_dom", "penalties_ext", "penalty_oui"])
        for p, pb, y, m in sorted(rows, key=lambda r: r[3].kickoff):
            r = _names(conn, m.fixture_id)
            ko = datetime.fromisoformat(r["kickoff"]).astimezone(tz)
            w.writerow([ko.strftime("%d/%m/%Y %H:%M"), r["league"], r["home_name"], r["away_name"],
                        r["referee"] or "", f"{p*100:.1f}", f"{1/p:.2f}", f"{pb*100:.1f}",
                        m.home_pens, m.away_pens, "oui" if y else "non"])


def cmd_sync(args) -> int:
    cfg = load_config()
    p = paths(cfg)
    conn = connect(p["db"])
    summary = sync(cfg, conn)
    print({k: v for k, v in summary.items() if k != "leagues"})
    for slug, info in (summary.get("leagues") or {}).items():
        print(f"  {slug:18s} {str(info.get('name')):40s} matchs={info.get('events')} ok={info.get('ok')}")
    rows = conn.execute(
        "SELECT league_id, season, COUNT(*) n, SUM(events_state=1) ok, SUM(events_state=2) nodata, "
        "AVG(CASE WHEN events_state=1 THEN home_pens+away_pens END) pen, "
        "AVG(CASE WHEN events_state=1 THEN (home_pens+away_pens)>0 END) p1, "
        "SUM(referee IS NOT NULL) refs "
        "FROM fixtures WHERE status IN ('FT','AET','PEN') GROUP BY league_id, season ORDER BY league_id, season"
    ).fetchall()
    print("ligue / saison / matchs joués / analysés / sans données / penalties par match / % matchs avec penalty / arbitre connu")
    for r in rows:
        print(f"  {r['league_id']:18s} {r['season']} {r['n']:5d} {r['ok'] or 0:5d} {r['nodata'] or 0:5d} "
              f"{(r['pen'] or 0):.3f} {(r['p1'] or 0)*100:5.1f} % {r['refs'] or 0:5d}")
    return 0


def cmd_experiment(args) -> int:
    from .experiment import format_markdown, run_goals, run_penalty
    cfg = load_config()
    p = paths(cfg)
    conn = connect(p["db"])
    keys = league_keys(cfg)
    matches = load_matches(conn, keys)
    players = PlayerData.load(conn, keys)
    until = _parse_day(args.date_from)
    test_to = _parse_day(args.date_to) + timedelta(days=1, seconds=-1)
    base = dict(cfg.get("model") or {})
    base.update(load_params(p["params"])[0])
    log.info("Expérience penalties (%d matchs)…", len(matches))
    pen = run_penalty(matches, base, players, until, test_to, tune_days=args.days, log=log.info)
    log.info("Expérience buts…")
    gbase = load_goal_params(cfg, p["params"])
    goals = run_goals(matches, gbase, until, test_to, tune_days=args.days, log=log.info)
    md = format_markdown(pen, goals, f"{args.date_from} → {args.date_to}")
    print(md)
    step_summary(md)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(md + "\n")
    if args.save:
        save_params(p["params"], params=pen["params"], goals=goals["params"],
                    skill=pen["table"][-1]["skill"])
    if args.telegram:
        last, first = pen["table"][-1], pen["table"][0]
        changed = {k: v for k, v in pen["params"].items() if base.get(k) != v}
        text = (f"⚙️ <b>Auto-réglage hebdomadaire</b> ({args.date_from} → {args.date_to})\n"
                f"Gain vs moyenne : {first['skill']*100:+.2f} % avant → <b>{last['skill']*100:+.2f} %</b> après\n"
                f"10 % les plus probables : penalty réel {last['top10']*100:.0f} % (prévu {last['top10_pred']*100:.0f} %)\n"
                + (f"Coefficients modifiés : {changed}" if changed else "Coefficients inchangés."))
        broadcast(text, subscribers=False)
    return 0


def cmd_status(args) -> int:
    api = make_api(load_config())
    print(f"Plan : {api.plan} · requêtes restantes aujourd'hui : {api.remaining_day}/{api.limit_day}")
    return 0


def cmd_telegram_id(args) -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chats = find_chat_ids(token)
    if not chats:
        print("Aucun message trouvé : envoie d'abord « bonjour » à ton bot sur Telegram, puis relance.")
    for cid, name in chats:
        print(f"chat_id = {cid}  ({name})")
    return 0


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(prog="agent", description="Agent d'analyse des penalties")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--no-sync", action="store_true", help="ne pas appeler l'API (données locales)")
    r.add_argument("--no-telegram", action="store_true")
    sub.add_parser("sync", help="collecte seulement")
    b = sub.add_parser("backtest")
    b.add_argument("--tune", action="store_true", help="tester plusieurs réglages et garder le meilleur")
    b.add_argument("--days", type=int, default=120, help="période testée (jours)")
    b.add_argument("--until", help="auto-réglage avec les matchs d'avant cette date seulement (AAAA-MM-JJ)")
    b.add_argument("--what", choices=["all", "penalty", "goals", "features"], default="all",
                   help="modèle(s) à régler (features = surface + joueurs)")
    b.add_argument("--compare", action="store_true", help="compare avec le modèle sans surface ni joueurs")
    b.add_argument("--from", dest="date_from", help="début de la période testée (AAAA-MM-JJ)")
    b.add_argument("--to", dest="date_to", help="fin de la période testée (AAAA-MM-JJ)")
    b.add_argument("--top", type=int, default=25, help="nombre de meilleurs matchs listés")
    b.add_argument("--csv", help="fichier CSV de toutes les prédictions testées")
    b.add_argument("--no-telegram", action="store_true")
    e = sub.add_parser("experiment", help="ce que chaque coefficient apporte")
    e.add_argument("--from", dest="date_from", required=True)
    e.add_argument("--to", dest="date_to", required=True)
    e.add_argument("--days", type=int, default=56, help="échantillon de réglage avant la période (jours)")
    e.add_argument("--out", help="fichier markdown du rapport")
    e.add_argument("--save", action="store_true", help="enregistrer les réglages finaux")
    e.add_argument("--telegram", action="store_true", help="envoyer un résumé sur Telegram")
    sub.add_parser("bot", help="répondre aux messages du bot (/start, /stop, /pronos)")
    sub.add_parser("status")
    sub.add_parser("telegram-id")
    args = ap.parse_args(argv)
    return {"run": cmd_run, "backtest": cmd_backtest, "status": cmd_status,
            "telegram-id": cmd_telegram_id, "sync": cmd_sync, "experiment": cmd_experiment,
            "bot": cmd_bot}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
