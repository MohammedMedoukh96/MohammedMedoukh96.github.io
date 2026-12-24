#!/usr/bin/env python3
"""Keeps MM4Games/games.json in step with the stores. Run every day by .github/workflows/update-games.yml.

games.json is the list the "More games" window of our games downloads. This script:
  * asks Apple's public lookup service for every app of the developer account
      - a new app is added to the list by itself (name, first sentence of its description, icon)
      - an app that is no longer on the App Store gets "iosLive": false
      - the icon of every App Store app is saved next to the list (256 px PNG) when it changes
  * opens the Google Play page of every package in the list: "androidLive" is true when the page exists.
    Google has no public list of a developer's apps, so a NEW Android game needs its package typed once
    in games.json ("android": "com.MM4Games.something").
  * never removes an entry, and changes nothing when a store cannot be reached.

"iconHoldUntilVersion": "2.0.0" keeps a hand-made icon until the App Store shows that version.
Edit by hand any time: "tag" (the line under the name), "name", "android", and "hidden": true to hide a game.
"""
import hashlib, json, os, re, sys, urllib.error, urllib.request
from datetime import datetime, timezone

ARTIST_ID = "1768257428"  # Apple developer account (Mohammed Medoukh)
SITE = "https://mohammedmedoukh96.github.io/MM4Games/"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "MM4Games")
LIST = os.path.join(ROOT, "games.json")
ICONS = os.path.join(ROOT, "assets", "games")
UA = {"User-Agent": "Mozilla/5.0 (compatible; MM4Games-list-updater)"}


def fetch(url, timeout=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.status, r.read()


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "")).strip("-")[:40] or "game"


def first_sentence(text, limit=90):
    text = " ".join((text or "").split())
    cut = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    if len(cut) > limit:
        cut = cut[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return cut


def main():
    with open(LIST, encoding="utf-8") as f:
        data = json.load(f)
    before = json.dumps(data["games"], sort_keys=True, ensure_ascii=False)
    games = data["games"]

    # ---- App Store
    apps = None
    try:
        _, body = fetch("https://itunes.apple.com/lookup?id=%s&entity=software&country=us&limit=200" % ARTIST_ID)
        results = json.loads(body).get("results", [])
        apps = [r for r in results if r.get("wrapperType") == "software"]
        if not apps:  # an empty answer is treated as "could not ask", never as "all games removed"
            apps = None
            print("App Store: empty answer, left as it is")
    except Exception as e:  # noqa: BLE001
        print("App Store: could not ask (%s), left as it is" % e)
    if apps is not None:
        by_ios = {str(g.get("ios") or ""): g for g in games if g.get("ios")}
        seen = set()
        for app in apps:
            ios = str(app.get("trackId"))
            seen.add(ios)
            game = by_ios.get(ios)
            if game is None:
                ids = {g["id"] for g in games}
                gid = slug(app.get("trackName", "game"))
                while gid in ids:
                    gid += "-2"
                game = {"id": gid, "name": app.get("trackName", ""),
                        "tag": {"en": first_sentence(app.get("description")), "ar": ""},
                        "icon": "", "ios": ios, "iosLive": True, "android": "", "androidLive": False, "hidden": False}
                games.append(game)
                print("App Store: new game added:", game["name"])
            game["iosLive"] = True
            art = app.get("artworkUrl512") or app.get("artworkUrl100") or ""
            hold = game.get("iconHoldUntilVersion")
            if hold:
                # a new icon was put here by hand before its update is live; keep it until the App Store
                # shows that version, then drop the hold so the icon follows the store again
                def _v(x):
                    return [int(n) for n in re.findall(r"\d+", x or "")]
                if _v(app.get("version")) >= _v(hold):
                    del game["iconHoldUntilVersion"]
                    hold = None
            if art and not hold:
                # the address of the store picture changes when the icon changes; the downloaded bytes are not
                # the same twice, so the address (not the file) decides whether there is a new icon
                version = hashlib.sha1(art.encode()).hexdigest()[:8]
                path = os.path.join(ICONS, game["id"] + ".png")
                wanted = "%sassets/games/%s.png?v=%s" % (SITE, game["id"], version)
                if game.get("icon") != wanted or not os.path.exists(path):
                    try:
                        _, png = fetch(re.sub(r"/\d+x\d+bb\.(jpg|png)$", "/256x256bb.png", art))
                        if png[:8] == b"\x89PNG\r\n\x1a\n":
                            with open(path, "wb") as f:
                                f.write(png)
                            game["icon"] = wanted
                    except Exception as e:  # noqa: BLE001
                        print("icon of %s: %s" % (game["id"], e))
        for ios, game in by_ios.items():
            if ios not in seen and game.get("iosLive"):
                game["iosLive"] = False
                print("App Store: no longer listed:", game["name"])

    # ---- Google Play: is the page of each known package there?
    for game in games:
        pkg = game.get("android") or ""
        if not pkg:
            game["androidLive"] = False
            continue
        try:
            status, _ = fetch("https://play.google.com/store/apps/details?id=%s&hl=en&gl=US" % pkg)
            live = status == 200
        except urllib.error.HTTPError as e:
            if e.code != 404:
                print("Google Play %s: HTTP %s, left as it is" % (pkg, e.code))
                continue
            live = False
        except Exception as e:  # noqa: BLE001
            print("Google Play %s: %s, left as it is" % (pkg, e))
            continue
        if bool(game.get("androidLive")) != live:
            print("Google Play: %s is now %s" % (game["name"], "listed" if live else "not listed"))
        game["androidLive"] = live

    after = json.dumps(games, sort_keys=True, ensure_ascii=False)
    if after == before:
        print("No change.")
        return 0
    data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with open(LIST, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("games.json updated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
