from agent.commentary import norm_name, parse_commentary, parse_rosters, team_stats


def line(seq, text, period=1, team=None):
    play = {"period": {"number": period}, "text": text}
    if team:
        play["team"] = {"displayName": team}
    return {"sequence": seq, "text": text, "play": play}


SUMM = {"commentary": [
    line(1, "Attempt missed. Sion Oppong (Toulouse) right footed shot from the centre of the box is close.", team="Toulouse"),
    line(2, "Attempt saved. Estéban Lepaul (Rennes) left footed shot from outside the box is saved.", team="Stade Rennais"),
    line(3, "Attempt blocked. Casper Tengstedt (Toulouse) header from very close range is blocked."),
    line(4, "Penalty Toulouse. Sion Oppong draws a foul in the penalty area."),
    line(5, "Penalty conceded by Aboubakar Nagida (Rennes) after a foul in the penalty area."),
    line(6, "Goal! Toulouse 2, Rennes 0. Casper Tengstedt (Toulouse) converts the penalty with a right footed shot to the bottom left corner.", team="Toulouse"),
    line(7, "Penalty conceded by Alexis Vossah (Toulouse) with a handball in the penalty area.", period=2),
    line(8, "VAR Decision: Penalty Rennes.", period=2),
    line(9, "Penalty saved! Toulouse 3, Rennes 1. Estéban Lepaul (Rennes) fails to capitalise on this great opportunity, right footed shot saved.", period=2),
    line(10, "Goal! Toulouse 3, Rennes 2. Estéban Lepaul (Rennes) right footed shot from the left side of the box to the bottom left corner.", period=2, team="Stade Rennais"),
    line(11, "Penalty Rennes. X draws a foul in the penalty area.", period=5),
]}


def test_parse_commentary():
    r = parse_commentary(SUMM, "Toulouse", "Stade Rennais")
    assert r["box"] == {"home": 2, "away": 1}
    pens = {p["side"]: p for p in r["pens"]}
    assert pens["home"]["winner"] == "Sion Oppong" and pens["home"]["conceder"] == "Aboubakar Nagida"
    assert pens["home"]["taker"] == "Casper Tengstedt" and pens["home"]["scored"] == 1
    assert pens["away"]["conceder"] == "Alexis Vossah" and pens["away"]["handball"] == 1
    assert pens["away"]["taker"] == "Estéban Lepaul" and pens["away"]["scored"] == 0
    assert len(r["pens"]) == 2  # le penalty de la séance de tirs au but est ignoré


def test_rosters_and_stats():
    summ = {"rosters": [{"homeAway": "home", "roster": [
        {"starter": True, "athlete": {"displayName": "Estéban Lepaul"}},
        {"starter": False, "subbedIn": True, "athlete": {"displayName": "Sub Guy"}},
        {"starter": False, "athlete": {"displayName": "Bench Guy"}}]}],
        "boxscore": {"teams": [{"homeAway": "home", "statistics": [
            {"name": "totalShots", "displayValue": "14"}, {"name": "wonCorners", "displayValue": "5"},
            {"name": "possessionPct", "displayValue": "36.1"}]}]}}
    ro = parse_rosters(summ)
    assert ro["home"] == {"esteban lepaul": 1, "sub guy": 0}
    assert team_stats(summ)["home"]["corners"] == 5.0
    assert norm_name("Estéban Lepaul") == "esteban lepaul"
