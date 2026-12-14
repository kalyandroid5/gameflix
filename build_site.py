#!/usr/bin/env python3
"""Fetch games from the IGDB database and build the site/ folder.

Run:  TWITCH_CLIENT_ID=... TWITCH_CLIENT_SECRET=... python build_site.py
Test without keys:  python build_site.py --mock
"""
import datetime
import json
import os
import pathlib
import random
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).parent
CLIENT_ID = os.environ.get("TWITCH_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("TWITCH_CLIENT_SECRET", "")
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
TODAY = datetime.date.today()
UTC = datetime.timezone.utc
FIELDS = ("name,slug,first_release_date,aggregated_rating,aggregated_rating_count,rating,rating_count,"
          "total_rating_count,hypes,genres.name,cover.image_id")
MAIN_GAMES = "parent_game = null & version_parent = null"   # skips DLC and re-released editions
_token = None


def ts(date):
    """Date -> unix timestamp (IGDB stores release dates this way)."""
    return int(datetime.datetime(date.year, date.month, date.day, tzinfo=UTC).timestamp())


def get_token():
    url = "https://id.twitch.tv/oauth2/token?" + urllib.parse.urlencode(
        {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "grant_type": "client_credentials"})
    with urllib.request.urlopen(urllib.request.Request(url, method="POST"), timeout=30) as r:
        return json.load(r)["access_token"]


def igdb(endpoint, query):
    """Send one IGDB query (with retries). Returns a list, empty if it keeps failing."""
    global _token
    for attempt in range(4):
        try:
            if _token is None:
                _token = get_token()
            req = urllib.request.Request(
                f"https://api.igdb.com/v4/{endpoint}", data=query.encode("utf-8"), method="POST",
                headers={"Client-ID": CLIENT_ID, "Authorization": "Bearer " + _token, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=40) as r:
                time.sleep(0.3)  # IGDB allows about 4 requests per second
                return json.load(r)
        except urllib.error.HTTPError as e:
            print(f"  retry {attempt + 1} for {endpoint}: HTTP {e.code}")
            if e.code in (401, 403):
                _token = None
        except Exception as e:
            print(f"  retry {attempt + 1} for {endpoint}: {type(e).__name__}")
        time.sleep(2 * (attempt + 1))
    print(f"  gave up on {endpoint}")
    return []


def esc(text):
    return text.replace("\\", "\\\\").replace('"', '\\"')


def cover(g, size="t_cover_big"):
    image_id = (g.get("cover") or {}).get("image_id")
    return f"https://images.igdb.com/igdb/image/upload/{size}/{image_id}.jpg" if image_id else ""


def norm(g):
    """Turn an IGDB game into the small record the page uses."""
    t = g.get("first_release_date")
    released = datetime.datetime.fromtimestamp(t, UTC).date().isoformat() if t else ""
    genres = [x["name"] for x in (g.get("genres") or []) if x.get("name") and x["name"] != "Indie"]
    future = released > TODAY.isoformat()
    count = g.get("total_rating_count") or g.get("rating_count") or 0
    return {
        "gid": g.get("id"),
        "id": g.get("slug", ""),
        "name": g.get("name", "?"),
        "year": int(released[:4]) if released else 0,
        "released": released,
        "critic": round((g.get("aggregated_rating") or 0) / 10, 1),   # average of critic reviews /10
        "players": round((g.get("rating") or 0) / 10, 1),             # IGDB users /10
        "playtime": 0,                                                # filled in later
        "count": count,
        "added": (g.get("hypes") or 0) if future else count,         # popularity measure
        "genre": genres[0] if genres else "Other",
        "img": cover(g),
    }


def query_games(where, sort, limit=500, pages=1):
    out = []
    for p in range(pages):
        res = igdb("games", f"fields {FIELDS}; where {where}; sort {sort}; limit {limit}; offset {p * limit};")
        out += res
        if len(res) < limit:
            break
    return out


def find_company(name):
    res = igdb("companies", f'search "{esc(name)}"; fields name; limit 5;')
    if not res:
        print(f"  company not found: {name}")
        return None
    exact = [r for r in res if r["name"].lower() == name.lower()]
    best = (exact or res)[0]
    print(f"  {name} -> {best['name']}")
    return best["id"]


def find_game(title):
    res = igdb("games", f'search "{esc(title)}"; fields {FIELDS}; limit 10;')
    clean = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    exact = [r for r in res if clean(r.get("name", "")) == clean(title)]
    pool = exact or res
    return max(pool, key=lambda r: r.get("total_rating_count") or 0) if pool else None


def add_playtimes(games):
    """Look up hours-to-beat for every game (IGDB 'time to beat' data, in seconds)."""
    ids = sorted({g["gid"] for g in games if g.get("gid")})
    hours = {}
    for i in range(0, len(ids), 400):
        chunk = ",".join(map(str, ids[i:i + 400]))
        for r in igdb("game_time_to_beats", f"fields game_id,hastily,normally,completely; where game_id = ({chunk}); limit 500;"):
            secs = r.get("normally") or r.get("hastily") or r.get("completely") or 0
            if secs:
                hours[r["game_id"]] = max(1, round(secs / 3600))
    for g in games:
        g["playtime"] = hours.get(g.get("gid"), 0)
        g.pop("gid", None)


def good(g, rule):
    return g["year"] >= CFG["min_year"] and g["critic"] >= rule["min_critic"] and g["players"] >= rule["min_players"]


WIKI_URL = ("https://en.wikipedia.org/w/api.php?action=parse&page=The_Game_Award_for_Game_of_the_Year"
            "&prop=text&format=json&formatversion=2&redirects=1")


class _Tables(HTMLParser):
    """Collects every table row as a list of cells (text + style)."""

    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = {"text": "", "style": (a.get("style") or "").lower(), "skip": 0}
        elif tag == "sup" and self.cell is not None:
            self.cell["skip"] += 1  # footnote numbers like [12]

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
        elif tag == "sup" and self.cell is not None and self.cell["skip"]:
            self.cell["skip"] -= 1

    def handle_data(self, data):
        if self.cell is not None and not self.cell["skip"]:
            self.cell["text"] += data


def parse_goty_html(html):
    """Return {year: title}. The winner is the gold-highlighted row of each year."""
    p = _Tables()
    p.feed(html)
    year, out = None, {}
    for row in p.rows:
        for c in row:
            t = c["text"].strip()
            if re.match(r"^(19|20)\d\d\b", t) and len(t) <= 12:
                year = int(t[:4])
                break
        if year and any("faeb86" in c["style"] for c in row):
            for c in row:
                t = re.sub(r"\s+", " ", c["text"]).strip()
                if t and not re.match(r"^(19|20)\d\d\b", t):
                    out.setdefault(year, t)
                    break
    return out


def fetch_wiki_goty():
    """Read the winners table from Wikipedia. Returns {} on any problem."""
    try:
        req = urllib.request.Request(WIKI_URL, headers={"User-Agent": "GameFlixBot/1.0 (personal project)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            html = json.load(r)["parse"]["text"]
        return parse_goty_html(html)
    except Exception as e:
        print("  Wikipedia lookup failed:", type(e).__name__)
        return {}



def build_live():
    rule = CFG["top_rated"]
    start, now = ts(datetime.date(CFG["min_year"], 1, 1)), ts(TODAY)
    window = f"first_release_date >= {start} & first_release_date <= {now} & {MAIN_GAMES}"
    quality = f"aggregated_rating >= {int(rule['min_critic'] * 10)} & aggregated_rating_count >= 4 & rating >= {int(rule['min_players'] * 10)}"

    print("Finding studios...")
    ids = [i for i in (find_company(n) for n in CFG["developers"] + CFG["publishers"]) if i]
    ids = list(dict.fromkeys(ids))

    print("Top rated games from big studios...")
    aaa = {}
    for i in range(0, len(ids), 15):
        chunk = ",".join(map(str, ids[i:i + 15]))
        for raw in query_games(f"involved_companies.company = ({chunk}) & {window} & {quality}", "aggregated_rating desc"):
            aaa[raw["id"]] = norm(raw)

    print("Top rated indie games...")
    indie = {r["id"]: norm(r) for r in query_games(f"genres = (32) & {window} & {quality}", "total_rating_count desc", pages=2)}

    print("Popular games...")
    dv = CFG["divisive"]
    popular = {r["id"]: norm(r) for r in query_games(
        f"{window} & total_rating_count >= {dv['min_ratings']} & (aggregated_rating < {int(dv['max_critic'] * 10)} | rating < {int(dv['max_players'] * 10)})",
        "total_rating_count desc", limit=200)}

    print("Upcoming games...")
    end = ts(TODAY + datetime.timedelta(days=30 * CFG["upcoming_months"]))
    soon = {r["id"]: norm(r) for r in query_games(
        f"first_release_date > {now} & first_release_date < {end} & hypes > 5 & {MAIN_GAMES}", "hypes desc", limit=100)}

    print("Game of the Year winners...")
    entries = json.loads((ROOT / "goty.json").read_text(encoding="utf-8"))
    known = {e["year"] for e in entries}
    for year, title in sorted(fetch_wiki_goty().items()):
        if year in known or year > TODAY.year or year < 2014:
            continue
        # Safety check: the game must exist in IGDB and be released that year or the year before.
        hit = find_game(title)
        if hit and norm(hit)["year"] in (year, year - 1):
            print(f"  new winner found: {year} {hit['name']}")
            entries.append({"year": year, "title": hit["name"]})
        else:
            print(f"  ignored unverified winner: {year} {title}")
    goty = []
    for entry in entries:
        found = find_game(entry["title"])
        g = norm(found) if found else {"gid": None, "id": "", "name": entry["title"], "year": entry["year"], "critic": 0, "players": 0,
                                         "playtime": 0, "count": 0, "added": 0, "genre": "Other", "img": "", "released": ""}
        g["goty"] = entry["year"]
        g["name"] = entry["title"]
        goty.append(g)

    indie_ids = {g["id"] for g in indie.values()}
    aaa = [g for g in aaa.values() if good(g, rule) and g["id"] not in indie_ids]
    indie = [g for g in indie.values() if good(g, rule)]
    popular = [g for g in popular.values() if 0 < g["critic"] <= dv["max_critic"] or 0 < g["players"] <= dv["max_players"]]
    soon = [g for g in soon.values() if g["released"] > TODAY.isoformat()]

    print("Looking up hours to beat...")
    add_playtimes(goty + aaa + indie + popular + soon)
    return goty, aaa, indie, popular, soon


def build_mock():
    """Fake data so the page can be tested without an API key."""
    random.seed(1)
    genres = ["Action", "RPG", "Shooter", "Adventure", "Puzzle", "Platformer"]

    def fake(n, ylo, yhi, clo, chi, plo, phi, prefix):
        out = []
        for i in range(n):
            out.append({"id": f"{prefix}-{i}", "name": f"{prefix.title()} Game {i + 1}", "year": random.randint(ylo, yhi),
                        "released": "", "playtime": random.randint(4, 90), "critic": round(random.uniform(clo, chi), 1), "players": round(random.uniform(plo, phi), 1),
                        "count": 5000, "added": 9000, "genre": random.choice(genres), "img": ""})
        return out

    goty = fake(13, 2014, 2026, 8.5, 10, 7, 9.5, "goty")
    for i, g in enumerate(goty):
        g["goty"] = 2014 + i
    soon = fake(10, 2027, 2028, 0, 0, 0, 0, "soon")
    return goty, fake(60, 2005, 2026, 8.5, 9.9, 8, 9.5, "aaa"), fake(30, 2005, 2026, 8.5, 9.5, 8, 9.5, "indie"), \
        fake(15, 2005, 2026, 5, 7.4, 2, 6.5, "popular"), soon


def main():
    mock = "--mock" in sys.argv
    if not mock and not (CLIENT_ID and CLIENT_SECRET):
        sys.exit("Set TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET first (see README). Or run with --mock to test.")
    goty, aaa, indie, popular, soon = build_mock() if mock else build_live()

    limit = CFG["row_limit"]
    by_score = lambda g: (-(g["critic"] + g["players"]), -g["added"])
    sections = [
        {"id": "goty", "title": "Game of the Year winners", "sub": "One winner per year since The Game Awards began in 2014.", "filter": False, "games": sorted(goty, key=lambda g: -g["goty"])},
        {"id": "aaa", "title": "Top rated games from big studios", "sub": "High scores from both critics and players.", "filter": True, "games": sorted(aaa, key=by_score)[:limit]},
        {"id": "indie", "title": "Top rated indie games", "sub": "Smaller teams, big scores.", "filter": True, "games": sorted(indie, key=by_score)[:limit]},
        {"id": "popular", "title": "Popular but divisive", "sub": "Played by many people, but critics or players were not impressed.", "filter": False, "games": sorted(popular, key=lambda g: -g["added"])[:limit]},
        {"id": "soon", "title": "Anticipated upcoming games", "sub": "Most wishlisted games that have not been released yet.", "filter": False, "games": sorted(soon, key=lambda g: -g["added"])[:limit]},
    ]
    data = {"updated": TODAY.isoformat(), "sections": sections}

    out = ROOT / "site"
    out.mkdir(exist_ok=True)
    (out / "games.json").write_text(json.dumps(data), encoding="utf-8")
    # copy the app files (template, icons, manifest, service worker); the service worker gets a version stamp
    shutil.copy(ROOT / "template.html", out / "index.html")
    for f in (ROOT / "static").iterdir():
        if f.name == "sw.js":
            (out / f.name).write_text(f.read_text(encoding="utf-8").replace("/*VERSION*/", datetime.datetime.now().strftime("%Y%m%d%H%M%S")), encoding="utf-8")
        else:
            shutil.copy(f, out / f.name)
    print("Built site/index.html with", {s["id"]: len(s["games"]) for s in sections})


if __name__ == "__main__":
    main()
