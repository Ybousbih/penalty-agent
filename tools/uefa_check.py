"""Pourquoi peu de matchs de Coupes d'Europe ? Inspection du calendrier ESPN."""
import json
import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"
B = "https://site.api.espn.com/apis/site/v2/sports/soccer"
for slug in ("uefa.champions", "uefa.europa"):
    r = S.get(f"{B}/{slug}/scoreboard", timeout=20).json()
    lg = (r.get("leagues") or [{}])[0]
    print(slug, "season:", json.dumps(lg.get("season"))[:300])
    print("  calendar:", json.dumps(lg.get("calendar"))[:1500])
    for d in ("20261021", "20261022", "20261104", "20261105", "20261125", "20261126", "20251001", "20250917"):
        for extra in ({}, {"limit": 100}):
            x = S.get(f"{B}/{slug}/scoreboard", params={"dates": d, **extra}, timeout=20)
            evs = x.json().get("events", []) if x.status_code == 200 else []
            print(f"  {d} {extra} -> HTTP {x.status_code}, {len(evs)} matchs, saisons {sorted({(e.get('season') or {}).get('year') for e in evs})}")
