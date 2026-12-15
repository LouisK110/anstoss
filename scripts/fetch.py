"""Holt die europaeischen Ligen von football-data.org und speichert sie als data/*.json."""
import json, os, sys, time, urllib.request, datetime as dt

KEY = os.environ.get("FOOTBALL_DATA_KEY", "").strip()
OUT = sys.argv[1] if len(sys.argv) > 1 else "data"
CODES = ["CL", "PL", "PD", "SA", "FL1"]
STAGES = {"PLAYOFFS": "Play-offs", "LAST_16": "Achtelfinale", "QUARTER_FINALS": "Viertelfinale",
          "SEMI_FINALS": "Halbfinale", "FINAL": "Finale"}

def get(path):
    req = urllib.request.Request("https://api.football-data.org/v4" + path, headers={"X-Auth-Token": KEY})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    time.sleep(7)  # kostenloser Tarif: max. 10 Abrufe pro Minute
    return data

def team(t):
    return {"teamId": t.get("id"), "teamName": t.get("name") or "offen",
            "shortName": t.get("shortName") or t.get("name") or "offen",
            "tla": t.get("tla") or "?", "teamIconUrl": t.get("crest") or ""}

def convert(standings, matches):
    total = next((s["table"] for s in standings if s.get("type") == "TOTAL"), [])
    table = [dict(team(r["team"]), matches=r["playedGames"], won=r["won"], draw=r["draw"], lost=r["lost"],
                  points=r["points"], goals=r["goalsFor"], opponentGoals=r["goalsAgainst"],
                  goalDiff=r["goalDifference"]) for r in total]
    matches = sorted(matches, key=lambda m: m["utcDate"])
    rounds = {}
    for m in matches:
        league = m.get("stage") in (None, "REGULAR_SEASON", "LEAGUE_STAGE")
        m["_round"] = f'{m.get("matchday")}. Spieltag' if league else STAGES.get(m["stage"], m["stage"])
        rounds.setdefault(m["_round"], []).append(m)
    order = sorted(rounds, key=lambda k: sorted(x["utcDate"] for x in rounds[k])[len(rounds[k]) // 2])
    number = {name: i + 1 for i, name in enumerate(order)}
    out = []
    for m in matches:
        score = m.get("score") or {}
        full = score.get("fullTime") or {}
        status = m.get("status")
        has = full.get("home") is not None
        out.append({"matchDateTimeUTC": m["utcDate"],
                    "group": {"groupOrderID": number[m["_round"]], "groupName": m["_round"]},
                    "stage": m.get("stage"),
                    "team1": team(m["homeTeam"]), "team2": team(m["awayTeam"]),
                    "matchIsFinished": status in ("FINISHED", "AWARDED"),
                    "live": status in ("IN_PLAY", "PAUSED"),
                    "off": status in ("POSTPONED", "CANCELLED", "SUSPENDED"),
                    "matchResults": [{"resultTypeID": 2, "pointsTeam1": full["home"], "pointsTeam2": full["away"]}] if has else [],
                    "goals": []})
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    # Mitte jeder Runde zaehlt, damit einzelne verlegte Spiele die Auswahl nicht verschieben
    mid = lambda n: sorted(x["utcDate"] for x in rounds[n])[len(rounds[n]) // 2]
    cur = next((number[n] for n in order if mid(n) >= since), len(order) or 1)
    return {"table": table, "all": out, "cur": cur}

CACHE = sys.argv[2] if len(sys.argv) > 2 else "cache"
now = dt.date.today()
SEASON = now.year if now.month >= 7 else now.year - 1

def prev_table(code):
    """Tabelle der Vorsaison: einmal holen, danach nur noch aus dem Zwischenspeicher."""
    path = f"{CACHE}/prev_{code}.json"
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    if code.startswith("bl"):
        with urllib.request.urlopen(f"https://api.openligadb.de/getbltable/{code}/{SEASON - 1}", timeout=30) as r:
            rows = [{"teamId": t["teamInfoId"], "matches": t["matches"], "goals": t["goals"],
                     "opponentGoals": t["opponentGoals"]} for t in json.load(r)]
    else:
        st = get(f"/competitions/{code}/standings?season={SEASON - 1}")["standings"]
        rows = [{"teamId": r["team"]["id"], "matches": r["playedGames"], "goals": r["goalsFor"],
                 "opponentGoals": r["goalsAgainst"]}
                for r in next((s["table"] for s in st if s.get("type") == "TOTAL"), [])]
    if rows:
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w") as f:
            json.dump(rows, f, separators=(",", ":"))
    print(code, "Vorsaison neu geholt")
    return rows

def write_prev(code):
    try:
        with open(f"{OUT}/prev_{code}.json", "w") as f:
            json.dump(prev_table(code), f, separators=(",", ":"))
    except Exception as e:
        print(code, "keine Vorsaison:", e)

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for code in ["bl1", "bl2", "bl3"]:
        write_prev(code)
    if not KEY:
        print("Kein Schluessel hinterlegt, europaeische Ligen werden uebersprungen.")
        sys.exit(0)
    for code in CODES:
        data = convert(get(f"/competitions/{code}/standings")["standings"], get(f"/competitions/{code}/matches")["matches"])
        try:  # Torjaeger sind Zusatz: faellt der Abruf aus, bleibt der Rest erhalten
            data["scorers"] = [{"name": s["player"]["name"], "team": s["team"].get("shortName") or s["team"].get("name"),
                                "goals": s["goals"]} for s in get(f"/competitions/{code}/scorers?limit=15")["scorers"]]
        except Exception as e:
            print(code, "keine Torjaeger:", e)
            time.sleep(7)
        try:  # Vereinsinfos und Kader: ein Abruf pro Liga
            data["teams"] = {str(t["id"]): {"venue": t.get("venue"), "founded": t.get("founded"),
                             "coach": (t.get("coach") or {}).get("name"),
                             "squad": [{"name": p.get("name"), "pos": p.get("position"), "dob": p.get("dateOfBirth"),
                                        "nat": p.get("nationality")} for p in t.get("squad") or []]}
                             for t in get(f"/competitions/{code}/teams")["teams"]}
        except Exception as e:
            print(code, "keine Vereinsinfos:", e)
            time.sleep(7)
        write_prev(code)
        data["updated"] = dt.datetime.now(dt.timezone.utc).isoformat()
        with open(f"{OUT}/{code}.json", "w") as f:
            json.dump(data, f, separators=(",", ":"))
        print(code, len(data["table"]), "Teams,", len(data["all"]), "Spiele")
        if code == "PD":  # zur Kontrolle: Barcas juengste Spiele im Protokoll
            mine = [m for m in data["all"] if 81 in (m["team1"]["teamId"], m["team2"]["teamId"])]
            for m in [x for x in mine if x["matchIsFinished"]][-2:] + [x for x in mine if not x["matchIsFinished"]][:2]:
                r = m["matchResults"][0] if m["matchResults"] else None
                print("Barca:", m["matchDateTimeUTC"], m["team1"]["shortName"], "-", m["team2"]["shortName"],
                      f'{r["pointsTeam1"]}:{r["pointsTeam2"]}' if r else "offen", "fertig" if m["matchIsFinished"] else "")
