"""Vérifie l'accès à Understat (xG) et le format des données."""
import json
import requests

S = requests.Session()
S.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
                  "X-Requested-With": "XMLHttpRequest", "Accept": "application/json"})
for league, season in (("EPL", 2026), ("EPL", 2025), ("Ligue_1", 2026), ("La_liga", 2026), ("Bundesliga", 2026), ("Serie_A", 2026)):
    url = f"https://understat.com/getLeagueData/{league}/{season}"
    r = S.get(url, timeout=30)
    print(f"\n### {league} {season} -> HTTP {r.status_code}, {len(r.content)} octets")
    if r.status_code != 200:
        print(r.text[:300]); continue
    try:
        d = r.json()
    except Exception as e:
        print("pas du JSON :", r.text[:300]); continue
    print("clés :", list(d.keys()) if isinstance(d, dict) else type(d))
    dates = d.get("dates") or []
    played = [x for x in dates if x.get("isResult")]
    print("matchs :", len(dates), "joués :", len(played))
    if played and league == "EPL":
        print("exemple match :", json.dumps(played[-1], ensure_ascii=False)[:600])
    teams = d.get("teams") or {}
    if teams:
        t = next(iter(teams.values()))
        print("équipe ex :", t.get("title"), "| nb history :", len(t.get("history") or []))
        if league == "EPL":
            print("history ex :", json.dumps((t.get("history") or [{}])[-1], ensure_ascii=False)[:600])
