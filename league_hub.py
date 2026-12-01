"""League Hub: pull an ESPN fantasy football league and build league_hub.html.

  python league_hub.py          fetch from ESPN (uses config.json)
  python league_hub.py --demo   build with made-up data

Needs: pip install requests
"""
import json, random, sys, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl"
VIEWS = [("view", v) for v in ("mTeam", "mMatchup", "mSettings", "mStandings")]


def die(msg):
    sys.exit("ERROR: " + msg)


def fetch_season(cfg, year):
    import requests
    cookies = {}
    if cfg.get("espn_s2") and cfg.get("swid"):
        cookies = {"espn_s2": cfg["espn_s2"], "SWID": cfg["swid"]}
    lid = cfg["league_id"]
    urls = [(f"{BASE}/seasons/{year}/segments/0/leagues/{lid}", VIEWS),
            (f"{BASE}/leagueHistory/{lid}", VIEWS + [("seasonId", year)])]
    if year < 2018:
        urls.reverse()
    statuses = []
    for url, params in urls:
        r = requests.get(url, params=params, cookies=cookies, timeout=30)
        statuses.append(r.status_code)
        if r.status_code == 200:
            data = r.json()
            if isinstance(data, list):
                data = data[0] if data else None
            if data:
                return data
    code = 401 if 401 in statuses else statuses[-1]  # don't let a fallback 404 hide a 401
    login = "cookies sent" if cookies else "NO cookies in config.json"
    raise RuntimeError(f"ESPN returned HTTP {code} for {year} (tried: {statuses}, {login})")


def label_bracket(teams, games, reg_weeks, playoff_teams):
    """ESPN sometimes omits playoffTierType. Rebuild the championship bracket from seeds:
    a playoff game counts only while both teams are still unbeaten in the playoffs.
    Returns the teams still alive at the end."""
    seed = {t["id"]: t["seed"] for t in teams}
    alive = {i for i, s in seed.items() if 0 < s <= playoff_teams}
    for wk in sorted({g["wk"] for g in games if g["wk"] > reg_weeks}):
        out = set()
        for g in (g for g in games if g["wk"] == wk):
            h, a = g["h"], g["a"]
            real = h in alive and a in alive
            g["tier"] = "WINNERS_BRACKET" if real else "CONSOLATION"
            if real and g["win"]:
                if g["win"] == "T":  # higher seed advances
                    out.add(max(h, a, key=seed.get))
                else:
                    out.add(a if g["win"] == "H" else h)
        alive -= out
    return alive


def build(seasons, current_year):
    """Turn raw ESPN season payloads into the small structure the page uses.
    ESPN member IDs are replaced by numbers so they never reach the page."""
    managers, key_to_id = [], {}

    def manager_id(team, members):
        key = team.get("primaryOwner") or (team.get("owners") or [f"team{team['id']}"])[0]
        m = members.get(key, {})
        name = f"{m.get('firstName', '')} {m.get('lastName', '')}".strip() or m.get("displayName")
        if key not in key_to_id and name and name in managers:
            key_to_id[key] = managers.index(name)  # same person, second ESPN account
        if key not in key_to_id:
            key_to_id[key] = len(managers)
            managers.append(name or f"Manager {len(managers) + 1}")
        elif name:
            managers[key_to_id[key]] = name
        return key_to_id[key]

    out = []
    for year in sorted(seasons):
        d = seasons[year]
        s = d["settings"]
        sch = s["scheduleSettings"]
        members = {m["id"]: m for m in d.get("members", [])}
        teams = []
        for t in d["teams"]:
            rec = t["record"]["overall"]
            name = t.get("name") or f"{t.get('location', '')} {t.get('nickname', '')}".strip()
            teams.append({
                "id": t["id"], "name": name, "mgr": manager_id(t, members),
                "div": t.get("divisionId", 0),
                "w": rec["wins"], "l": rec["losses"], "t": rec["ties"],
                "pf": round(rec["pointsFor"], 2), "pa": round(rec["pointsAgainst"], 2),
                "seed": t.get("playoffSeed", 0),
                "final": t.get("rankFinal") or t.get("rankCalculatedFinal") or 0,
                "espnPct": (t.get("currentSimulationResults") or {}).get("playoffPct"),
            })
        games = []
        for g in d.get("schedule", []):
            if "home" not in g or "away" not in g:
                continue  # bye
            h, a = g["home"], g["away"]
            games.append({
                "wk": g["matchupPeriodId"], "h": h["teamId"], "a": a["teamId"],
                "hs": round(h.get("totalPoints", 0), 2), "as": round(a.get("totalPoints", 0), 2),
                "win": {"HOME": "H", "AWAY": "A", "TIE": "T"}.get(g.get("winner"), None),
                "tier": g.get("playoffTierType"),
            })
        reg, count = sch["matchupPeriodCount"], sch["playoffTeamCount"]
        if not any(g["tier"] for g in games if g["wk"] > reg):
            alive = label_bracket(teams, games, reg, count)
            if year < current_year:
                champs = {t["id"] for t in teams if t["final"] == 1}
                ok = alive == champs
                print(f"playoffs {year}: " + ("bracket matches ESPN's champion" if ok
                      else "WARNING, bracket does not match ESPN's champion"))
        out.append({
            "year": year, "name": s.get("name", "League"), "teams": teams, "games": games,
            "regWeeks": sch["matchupPeriodCount"],
            "playoffTeams": sch["playoffTeamCount"],
            "playoffWeeks": sch.get("playoffMatchupPeriodLength", 1) or 1,
            "tiebreak": sch.get("playoffSeedingRule", "TOTAL_POINTS_SCORED"),
            "median": s.get("scoringSettings", {}).get("scoringEnhancementType") == "WIN_BONUS_TOP_HALF",
        })
    return {"current": current_year, "managers": managers, "seasons": out,
            "built": datetime.datetime.now().strftime("%b %d, %Y %I:%M %p")}


def demo():
    """Made-up 12-team league in ESPN's payload shape."""
    rng = random.Random(7)
    seasons = {}
    for year in (2023, 2024, 2025, 2026):
        skill = {i: rng.gauss(112, 8) for i in range(1, 13)}
        rec = {i: {"wins": 0, "losses": 0, "ties": 0, "pointsFor": 0, "pointsAgainst": 0} for i in skill}
        order, schedule = list(skill), []
        for wk in range(1, 15):
            for k in range(6):
                h, a = order[k], order[11 - k]
                played = year < 2026 or wk <= 12
                hs = round(rng.gauss(skill[h], 20), 2) if played else 0
                aws = round(rng.gauss(skill[a], 20), 2) if played else 0
                win = "UNDECIDED" if not played else "HOME" if hs > aws else "AWAY"
                if played:
                    for me, opp, mine, theirs in ((h, a, hs, aws), (a, h, aws, hs)):
                        rec[me]["wins" if mine > theirs else "losses"] += 1
                        rec[me]["pointsFor"] += mine
                        rec[me]["pointsAgainst"] += theirs
                schedule.append({"matchupPeriodId": wk, "winner": win,
                                 "home": {"teamId": h, "totalPoints": hs},
                                 "away": {"teamId": a, "totalPoints": aws}})
            order = [order[0], order[-1]] + order[1:-1]
        ranked = sorted(skill, key=lambda i: (rec[i]["wins"], rec[i]["pointsFor"]), reverse=True)
        seasons[year] = {
            "settings": {"name": "DEMO LEAGUE (made-up data)", "scoringSettings": {},
                         "scheduleSettings": {"matchupPeriodCount": 14, "playoffTeamCount": 7,
                                              "playoffMatchupPeriodLength": 1,
                                              "playoffSeedingRule": "TOTAL_POINTS_SCORED"}},
            "members": [{"id": f"m{i}", "firstName": "Manager", "lastName": chr(64 + i)} for i in skill],
            "teams": [{"id": i, "name": f"Team {chr(64 + i)}", "primaryOwner": f"m{i}",
                       "record": {"overall": rec[i]}, "playoffSeed": ranked.index(i) + 1,
                       "rankCalculatedFinal": ranked.index(i) + 1 if year < 2026 else 0}
                      for i in skill],
            "schedule": schedule,
        }
    return build(seasons, 2026)


def live():
    path = HERE / "config.json"
    if not path.exists():
        die("config.json not found. Copy config.example.json to config.json and fill it in.")
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    year = int(cfg["year"])
    try:
        now = fetch_season(cfg, year)
    except RuntimeError as e:
        die(f"{e}. 401 means a private league with missing/expired cookies; 404 means a wrong league_id.")
    seasons = {year: now}
    start = int(cfg.get("start_year") or 2021)
    for y in now.get("status", {}).get("previousSeasons", []):
        if start <= y < year:
            try:
                seasons[y] = fetch_season(cfg, y)
                print("loaded", y)
            except Exception as e:  # one bad old season shouldn't stop the build
                print(f"skipped {y}: {e}")
    return build(seasons, year)


def render(data):
    blob = json.dumps(data).replace("<", "\\u003c")
    template = (HERE / "template.html").read_text(encoding="utf-8")
    return template.replace("/*DATA*/null", blob)


if __name__ == "__main__":
    is_demo = "--demo" in sys.argv
    data = demo() if is_demo else live()
    name = "demo" if is_demo else "league_hub"
    (HERE / f"{name}.html").write_text(render(data), encoding="utf-8")
    if not is_demo:
        (HERE / "league_data.json").write_text(json.dumps(data), encoding="utf-8")
    print(f"Done. Open {name}.html in your browser.")
