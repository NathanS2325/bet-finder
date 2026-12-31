import os, sys, json, html, datetime as dt, urllib.request
from zoneinfo import ZoneInfo

BANKROLL = 100      # update as your balance changes
MIN_EDGE = 0.02     # below 2% expected value = no bet
MAX_EDGE = 0.10     # bigger than this is usually stale or bad data
SPORTS = {"basketball_nba": "basketball/nba", "americanfootball_nfl": "football/nfl"}
PROPS = {"basketball_nba": "player_points,player_rebounds,player_assists",
         "americanfootball_nfl": "player_pass_yds,player_rush_yds,player_reception_yds"}
PROP_GAMES = 2      # each costs 3 credits a day
BOOKS = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM"}
ET = ZoneInfo("America/New_York")

def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)

def odds(sport):
    return get(f"https://api.the-odds-api.com/v4/sports/{sport}/odds?apiKey={os.environ['ODDS_API_KEY']}"
               f"&bookmakers=pinnacle,{','.join(BOOKS)}&markets=h2h,spreads,totals&oddsFormat=decimal")

def when(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))

def key_of(x):
    return (x["name"], x.get("point"), x.get("description"))

def fair(market):
    """Pinnacle prices with its margin removed, paired by player and line"""
    groups = {}
    for x in market["outcomes"]:
        pt = x.get("point")
        line = (x.get("description"), None if pt is None else abs(pt))
        groups.setdefault(line, []).append(x)
    probs = {}
    for pair in groups.values():
        if len(pair) != 2: continue
        total = sum(1 / x["price"] for x in pair)
        for x in pair: probs[key_of(x)] = 1 / x["price"] / total
    return probs

def prop_odds(sport, game_id):
    return get(f"https://api.the-odds-api.com/v4/sports/{sport}/events/{game_id}/odds?apiKey={os.environ['ODDS_API_KEY']}"
               f"&bookmakers=pinnacle,{','.join(BOOKS)}&markets={PROPS[sport]}&oddsFormat=decimal")

def candidates(sport, games, now):
    for g in games:
        start = when(g["commence_time"])
        if not now < start < now + dt.timedelta(hours=24): continue
        books = {b["key"]: {m["key"]: m for m in b["markets"]} for b in g["bookmakers"]}
        for key, sharp in books.get("pinnacle", {}).items():
            probs = fair(sharp)
            for book in BOOKS:
                for x in books.get(book, {}).get(key, {}).get("outcomes", []):
                    p = probs.get(key_of(x))
                    if p is None: continue
                    edge = p * x["price"] - 1
                    if MIN_EDGE <= edge <= MAX_EDGE:
                        yield dict(sport=sport, id=g["id"], game=f"{g['away_team']} at {g['home_team']}",
                                   teams=[g["away_team"], g["home_team"]], start=g["commence_time"],
                                   market=key, name=x["name"], point=x.get("point"), player=x.get("description"), book=BOOKS[book],
                                   price=x["price"], prob=p, edge=edge)

def injuries(pick):
    path = SPORTS[pick["sport"]]
    if not path: return ["No injury feed for college games. Check team news yourself."]
    try:
        data = get(f"https://site.api.espn.com/apis/site/v2/sports/{path}/injuries")
        found = [f"{i['athlete']['displayName']} ({t['displayName']}): {i['status']}"
                 for t in data["injuries"] if t["displayName"] in pick["teams"] for i in t["injuries"]]
        return found or ["None listed by the feed. Confirm before betting."]
    except Exception:
        return ["Injury feed unavailable. Check team news yourself."]

def american(d):
    return f"+{round((d-1)*100)}" if d >= 2 else f"{round(-100/(d-1))}"

def label(p):
    if p.get("player"):
        return f"{p['player']} {p['name']} {p['point']:g} {p['market'].replace('player_', '').replace('_', ' ')}"
    if p["market"] == "h2h": return f"{p['name']} to win"
    if p["market"] == "spreads": return f"{p['name']} {p['point']:+g}"
    return f"{p['name']} {p['point']:g} total points"

def stake(p):
    kelly = p["edge"] / (p["price"] - 1)
    return round(BANKROLL * min(kelly / 4, 0.02), 2)   # quarter Kelly, 2% cap per pick

def page(picks, log, errors, now):
    e = html.escape
    body = f"<h1>Today’s picks: {len(picks)}</h1>" if picks else "<h1>No bet today</h1><p>No price cleared the bar.</p>"
    for n, pick in enumerate(picks, 1):
        start = when(pick["start"]).astimezone(ET).strftime("%a %-I:%M %p ET")
        body += (f"<h2>{n}. {e(label(pick))}</h2><p class=big>{american(pick['price'])} at {pick['book']}</p>"
                 f"<p>{e(pick['game'])}, {start}</p><p>Stake up to ${stake(pick):.2f}. Estimated edge {pick['edge']:.1%}, "
                 f"win chance {pick['prob']:.0%}. Skip it if the price has gotten worse.</p>"
                 "<details><summary>Injuries</summary><ul>" + "".join(f"<li>{e(x)}</li>" for x in injuries(pick)) + "</ul></details>")
    if errors: body += f"<p>Couldn't load: {e(', '.join(errors))}</p>"
    checked = [x for x in log if "later_prob" in x]
    if checked:
        clv = sum(x["later_prob"] * x["price"] - 1 for x in checked) / len(checked)
        body += f"<h2>Track record</h2><p>Average edge at the later check: {clv:+.1%} over {len(checked)} picks. Negative means the method isn't working.</p>"
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>Today's bet</title><style>:root{color-scheme:light dark}body{font:17px/1.5 system-ui;max-width:32rem;"
            "margin:auto;padding:24px}h1{font-size:2.2rem;line-height:1.1}.big{font-size:1.5rem;font-weight:700;"
            "border-block:3px solid;padding:12px 0}small{opacity:.7}</style>" + body +
            f"<p><small>Updated {now.astimezone(ET):%b %-d, %-I:%M %p ET}. Not guaranteed. 21+. "
            "Gambling help in NC: 877-718-5543.</small></p>")

def main():
    now = dt.datetime.now(dt.timezone.utc)
    log = json.load(open("history.json")) if os.path.exists("history.json") else []
    if "check" in sys.argv:   # evening: see where the sharp line moved
        for p in log:
            if when(p["start"]) <= now: continue
            for g in odds(p["sport"]):
                if g["id"] != p["id"]: continue
                for b in g["bookmakers"]:
                    for m in b["markets"]:
                        if b["key"] == "pinnacle" and m["key"] == p["market"]:
                            q = fair(m).get((p["name"], p["point"], p.get("player")))
                            if q: p["later_prob"] = q
    else:
        found, errors, upcoming = [], [], []
        for s in SPORTS:
            try:
                games = odds(s)
                found += candidates(s, games, now)
                upcoming += [(g["commence_time"], s, g["id"]) for g in games
                             if now < when(g["commence_time"]) < now + dt.timedelta(hours=24)]
            except Exception as x:
                errors.append(s); print(s, type(x).__name__)
        for _, s, game_id in sorted(upcoming)[:PROP_GAMES]:
            try: found += candidates(s, [prop_odds(s, game_id)], now)
            except Exception as x:
                errors.append("player props"); print("props", type(x).__name__)
        if not upcoming and len(errors) == len(SPORTS): sys.exit("All odds requests failed. Check your API key and credits.")
        picks, used = [], set()
        for p in sorted(found, key=lambda p: p["edge"] / (p["price"] - 1), reverse=True):
            if p["id"] in used or len(picks) == 5: continue   # one pick per game
            used.add(p["id"]); picks.append(p)
            if not any(x["id"] == p["id"] for x in log): log.append(p)
        os.makedirs("docs", exist_ok=True)
        open("docs/index.html", "w").write(page(picks, log, errors, now))
    json.dump(log, open("history.json", "w"), indent=1)

if __name__ == "__main__": main()
