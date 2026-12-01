"""Inspecte le commentaire ESPN : tirs (zone), penalties (qui obtient / concède / tire),
statistiques d'équipe du boxscore, compositions."""
import collections
import json
import re

import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"
B = "https://site.api.espn.com/apis/site/v2/sports/soccer"

found = 0
for slug, day in (("eng.1", "20261129"), ("fra.1", "20261129"), ("eng.1", "20261122"), ("esp.1", "20261129"),
                  ("mex.1", "20261129"), ("eng.3", "20261129"), ("swe.1", "20261109")):
    sb = S.get(f"{B}/{slug}/scoreboard", params={"dates": day}, timeout=20).json()
    for ev in sb.get("events", [])[:6]:
        s = S.get(f"{B}/{slug}/summary", params={"event": ev["id"]}, timeout=20).json()
        com = s.get("commentary") or []
        texts = [c.get("text") or "" for c in com]
        pen = [t for t in texts if "penalty" in t.lower()]
        box = collections.Counter()
        for t in texts:
            m = re.search(r"from (the centre of the box|the left side of the box|the right side of the box|"
                          r"very close range|outside the box|more than \d+ yards|a difficult angle[^.]*|"
                          r"the left side of the six yard box|the right side of the six yard box|"
                          r"the centre of the box|long range[^.]*)", t)
            if m:
                box[m.group(1)] += 1
        print(f"\n### {slug} {ev.get('name')} : {len(com)} lignes de commentaire")
        if com and found < 2:
            print("  exemple brut :", json.dumps(com[min(5, len(com)-1)], ensure_ascii=False)[:400])
        print("  zones de tir :", dict(box))
        for t in pen[:6]:
            print("  PEN >", t[:220])
        bx = (s.get("boxscore") or {}).get("teams") or []
        if bx and found < 3:
            print("  stats équipe :", [(st.get("name"), st.get("displayValue")) for st in bx[0].get("statistics", [])][:40])
        ro = s.get("rosters") or []
        if ro and found < 2:
            r0 = ro[0]
            print("  roster clés :", list(r0.keys()), "| joueur ex :",
                  json.dumps((r0.get("roster") or [{}])[0], ensure_ascii=False)[:500])
        if pen:
            found += 1
        if found >= 6:
            break
    if found >= 6:
        break
