"""Diagnostic : vérifie le format réel des données ESPN (types d'événements
penalties, arbitres) et la validité des identifiants de ligues."""
import collections
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import yaml  # noqa: E402

from agent.espn import Espn, penalties_from_summary, referee_from_summary  # noqa: E402

espn = Espn(workers=8)
cfg = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "config.yaml"), encoding="utf-8"))
today = date.today()

print("=== Identifiants de ligues ===")
for l in cfg["leagues"]:
    sb = espn.scoreboard(l["espn"])
    if sb is None:
        print(f"  ❌ {l['espn']:18s} {l['name']}")
        continue
    lg = (sb.get("leagues") or [{}])[0]
    print(f"  ✅ {l['espn']:18s} {l['name']:32s} -> {lg.get('name')} | saison {(lg.get('season') or {}).get('year')} "
          f"| {len(lg.get('calendar') or [])} jours au calendrier")

print("\n=== Types d'événements (échantillon de matchs terminés) ===")
types = collections.Counter()
detail_types = collections.Counter()
pen_samples, off_samples, keys_seen = [], [], collections.Counter()
for slug in ("eng.1", "fra.1", "esp.1", "ita.1", "ger.1"):
    from agent.espn import _calendar_dates
    lg0 = ((espn.scoreboard(slug) or {}).get("leagues") or [{}])[0]
    days = sorted(d for d in _calendar_dates(lg0) if today - timedelta(days=40) <= d < today)[-4:]
    done = []
    for d in days:
        sb = espn.scoreboard(slug, d) or {}
        done += [e for e in sb.get("events", []) if ((e["competitions"][0].get("status") or {}).get("type") or {}).get("completed")]
    for ev in done[:25]:
        s = espn.summary(slug, ev["id"]) or {}
        keys_seen.update(s.keys())
        for k in s.get("keyEvents") or []:
            t = k.get("type") or {}
            types[(t.get("text"), t.get("type"))] += 1
            if "penalty" in json.dumps(t).lower() and len(pen_samples) < 4:
                pen_samples.append({kk: k.get(kk) for kk in ("type", "period", "clock", "team", "scoringPlay", "shootout", "text")})
        for d in (((s.get("header") or {}).get("competitions") or [{}])[0].get("details") or []):
            detail_types[((d.get("type") or {}).get("text"), d.get("penaltyKick"))] += 1
        offs = (s.get("gameInfo") or {}).get("officials")
        if offs and len(off_samples) < 2:
            off_samples.append(offs[:2])
        comp = ev["competitions"][0]
        h = int([c for c in comp["competitors"] if c["homeAway"] == "home"][0]["team"]["id"])
        a = int([c for c in comp["competitors"] if c["homeAway"] == "away"][0]["team"]["id"])
        hp, ap, ok = penalties_from_summary(s, h, a)
        if hp or ap or not ok:
            print(f"  {slug} {ev.get('name')} : penalties {hp}-{ap} données={ok} arbitre={referee_from_summary(s)}")

print("\nClés du summary :", dict(keys_seen))
print("\nTypes keyEvents :")
for (t, tt), n in types.most_common():
    print(f"  {n:4d}  {t!r:35s} {tt!r}")
print("\nTypes details (texte, penaltyKick) :", dict(detail_types))
print("\nExemples d'événements penalty :")
for p in pen_samples:
    print("  ", json.dumps(p, ensure_ascii=False)[:400])
print("\nExemples d'arbitres :", json.dumps(off_samples, ensure_ascii=False)[:800])
print(f"\nRequêtes : {espn.calls}, échecs : {espn.errors}")
