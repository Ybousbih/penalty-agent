"""Diagnostic des 3 sources de données (format réel, droits de la clé)."""
import json
import os

import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


def show(label, r, n=300):
    print(f"[{r.status_code}] {label} :: {r.text[:n].replace(chr(10), ' ')}")


print("=================== ESPN ===================")
base = "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard"
for params in ({}, {"dates": "20261122"}, {"dates": "20261101-20261130"},
               {"dates": "20261101-20261130", "limit": 1000}, {"dates": "20261101-20261130", "limit": 300}):
    try:
        show(f"scoreboard {params}", S.get(base, params=params, timeout=20), 160)
    except Exception as e:
        print("ERR", params, e)
for alt in ("https://site.web.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard?dates=20261122",
            "https://site.api.espn.com/apis/site/v2/sports/soccer/fra.1/scoreboard"):
    try:
        show(alt, S.get(alt, timeout=20), 160)
    except Exception as e:
        print("ERR", alt, e)

print("\n=================== API-FOOTBALL ===================")
key = os.environ.get("API_FOOTBALL_KEY")
if not key:
    print("pas de clé API_FOOTBALL_KEY")
else:
    H = {"x-apisports-key": key}
    B = "https://v3.football.api-sports.io"
    r = S.get(f"{B}/status", headers=H, timeout=30)
    print("status :", json.dumps(r.json().get("response"), ensure_ascii=False)[:500], r.json().get("errors"))
    r = S.get(f"{B}/leagues", headers=H, params={"id": 61}, timeout=30).json()
    seasons = [(s["year"], s.get("current")) for s in (r.get("response") or [{}])[0].get("seasons", [])][-4:]
    print("Ligue 1 saisons :", seasons, r.get("errors"))
    for season in (2026, 2025):
        r = S.get(f"{B}/fixtures", headers=H, params={"league": 61, "season": season,
                                                         "from": f"{season}-11-01", "to": f"{season}-11-30"}, timeout=30).json()
        resp = r.get("response") or []
        print(f"fixtures Ligue 1 nov {season} :", len(resp), "matchs | erreurs :", r.get("errors"))
        if resp:
            ids = [f["fixture"]["id"] for f in resp if f["fixture"]["status"]["short"] == "FT"][:20]
            r2 = S.get(f"{B}/fixtures", headers=H, params={"ids": "-".join(map(str, ids))}, timeout=30).json()
            pens = []
            for f in r2.get("response") or []:
                for ev in f.get("events") or []:
                    if "penalty" in (ev.get("detail") or "").lower():
                        pens.append({k: ev.get(k) for k in ("time", "type", "detail", "comments")})
            print("  fixtures?ids -> events présents :", all("events" in f for f in r2.get("response") or []),
                  "| arbitre ex :", (r2.get("response") or [{}])[0].get("fixture", {}).get("referee"),
                  "| erreurs :", r2.get("errors"))
            print("  penalties (échantillon) :", json.dumps(pens[:5], ensure_ascii=False))
            break
    print("x-ratelimit-requests-remaining :", requests.get(f"{B}/status", headers=H, timeout=30)
          .json().get("response", {}).get("requests"))

print("\n=================== FOOTBALL-DATA.ORG ===================")
fk = os.environ.get("FOOTBALL_DATA_KEY")
if not fk:
    print("pas de clé FOOTBALL_DATA_KEY")
else:
    H = {"X-Auth-Token": fk}
    B = "https://api.football-data.org/v4"
    r = S.get(f"{B}/competitions", headers=H, timeout=30)
    comps = [(c["code"], c["name"], (c.get("currentSeason") or {}).get("startDate")) for c in r.json().get("competitions", [])]
    print("compétitions accessibles :", comps, r.status_code)
    r = S.get(f"{B}/competitions/FL1/matches", headers=H,
              params={"dateFrom": "2026-11-01", "dateTo": "2026-11-30"}, timeout=30)
    ms = r.json().get("matches", [])
    print("Ligue 1 nov 2026 :", len(ms), "matchs", r.status_code, r.text[:200] if not ms else "")
    if ms:
        print("  clés d'un match :", list(ms[0].keys()))
        print("  arbitres :", ms[0].get("referees"))
        mid = next((m["id"] for m in ms if m.get("status") == "FINISHED"), ms[0]["id"])
        r = S.get(f"{B}/matches/{mid}", headers=H, timeout=30)
        m = r.json()
        print("  détail match clés :", list(m.keys()))
        print("  goals :", json.dumps(m.get("goals"), ensure_ascii=False)[:400])
        print("  penalties :", json.dumps(m.get("penalties"), ensure_ascii=False)[:300])
    r = S.get(f"{B}/competitions/FL1/matches", headers=H, params={"season": 2025}, timeout=30)
    print("Ligue 1 saison 2025-26 :", r.status_code, len(r.json().get("matches", [])), "matchs", r.text[:150] if r.status_code != 200 else "")
