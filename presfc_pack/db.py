"""Read-only access to the official President FC database (StreamingAssets/data).

Keys follow the edit-pack format:
  club    nation|league name|club name
  league  nation|level|league name
  player  nation|league name|club name|player id
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re

APP_ID = "5129200"
GAME_FOLDER = "President FC"
DATA_REL = os.path.join("President_Data", "StreamingAssets", "data")

POSITIONS = ["Gk", "Dc", "Dl", "Dr", "Dmc", "Dml", "Dmr", "Mc", "Ml", "Mr", "Amc", "Aml", "Amr", "Fc"]


def _steam_libraries() -> list[str]:
    roots = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            roots.append(os.path.join(base, "Steam"))
    libs = []
    for steam in roots:
        vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
        if os.path.exists(vdf):
            text = open(vdf, encoding="utf-8", errors="replace").read()
            libs += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', text)]
        libs.append(steam)
    for drive in "CDEFGH":
        libs.append(f"{drive}:\\SteamLibrary")
    seen, out = set(), []
    for p in libs:
        k = os.path.normcase(os.path.abspath(p))
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def find_game_dir() -> str | None:
    env = os.environ.get("PRESFC_GAME_DIR")
    if env and os.path.isdir(os.path.join(env, DATA_REL)):
        return env
    for lib in _steam_libraries():
        d = os.path.join(lib, "steamapps", "common", GAME_FOLDER)
        if os.path.isdir(os.path.join(d, DATA_REL)):
            return d
    return None


def workshop_dirs() -> list[str]:
    return [os.path.join(lib, "steamapps", "workshop", "content", APP_ID) for lib in _steam_libraries()
            if os.path.isdir(os.path.join(lib, "steamapps", "workshop", "content", APP_ID))]


class Database:
    def __init__(self, game_dir: str | None = None):
        self.game_dir = game_dir or find_game_dir()
        if not self.game_dir:
            raise FileNotFoundError("President FC not found. Set PRESFC_GAME_DIR to the game folder.")
        self.data_dir = os.path.join(self.game_dir, DATA_REL)
        self.version = self._json("db-version.json").get("version", "?")
        self.nations = {n["id"]: n for n in self._json("nations.json")}
        self.clubs: dict[str, dict] = {}
        self.leagues: dict[str, dict] = {}
        self.players: dict[str, dict] = {}
        self.player_key_by_id: dict[int, str] = {}
        self.squads: dict[str, list[str]] = {}
        self.league_of_club: dict[str, str] = {}
        self.traits: set[str] = set()

        for nat, leagues in self._json("leagues.json").items():
            for lg in leagues:
                self.leagues[f"{nat}|{lg['level']}|{lg['name']}"] = lg
        league_key = {(k.split("|")[0], v["name"]): k for k, v in self.leagues.items()}
        for nat, leagues in self._json("clubs.json").items():
            for lname, clubs in leagues.items():
                for c in clubs:
                    ck = f"{nat}|{lname}|{c['name']}"
                    self.clubs[ck] = c
                    self.squads[ck] = []
                    if (nat, lname) in league_key:
                        self.league_of_club[ck] = league_key[(nat, lname)]
        for f in sorted(glob.glob(os.path.join(self.data_dir, "players", "*.json"))):
            nat = os.path.splitext(os.path.basename(f))[0]
            for lname, clubs in json.load(open(f, encoding="utf-8")).items():
                for cname, plist in clubs.items():
                    ck = f"{nat}|{lname}|{cname}"
                    for p in plist:
                        pk = f"{ck}|{p['id']}"
                        self.players[pk] = p
                        self.player_key_by_id[p["id"]] = pk
                        self.squads.setdefault(ck, []).append(pk)
                        self.traits.update(p.get("tr", []))

        # ranges seen in the official data (used for warnings, not hard limits)
        def span(vals):
            vals = list(vals)
            return (min(vals), max(vals)) if vals else (0, 0)
        self.badge_pattern_range = span(c["badgePattern"] for c in self.clubs.values())
        self.badge_symbol_range = span(c["badgeSymbol"] for c in self.clubs.values())
        pats = [k.get("pat", 0) for c in self.clubs.values() for k in (c.get("colors", {}).get("home", {}),
                                                                       c.get("colors", {}).get("away", {}))]
        pats += [n.get("kit", {}).get(s, {}).get("pat", 0) for n in self.nations.values() for s in ("home", "away")]
        self.kit_pattern_range = (0, max(max(pats, default=0), 2))
        try:
            self.cities = {k: {c.lower() for c in v} for k, v in self._json("geo/cities.json").items()}
        except (OSError, ValueError):
            self.cities = {}
        for code, n in self.nations.items():
            self.cities.setdefault(code, set()).update(c.lower() for c in n.get("cities", []))
        self.managers: dict[str, dict] = {}
        for nat, leagues in self._json("managers.json").items():
            for lname, clubs in leagues.items():
                for cname, rec in clubs.items():
                    self.managers[f"{nat}|{lname}|{cname}"] = rec
        self.manager_traits = {t for m in self.managers.values() for t in m.get("tr", [])}
        self.max_player_id = max(self.player_key_by_id) if self.player_key_by_id else 0
        self.start_date = dt.date(int(self.version.split(".")[0]) if self.version[:4].isdigit() else 2026, 7, 1)

    def _json(self, rel):
        return json.load(open(os.path.join(self.data_dir, rel), encoding="utf-8"))

    # ---------------- lookups ----------------
    def age(self, birth: str) -> int:
        b = dt.date.fromisoformat(birth)
        d = self.start_date
        return d.year - b.year - ((d.month, d.day) < (b.month, b.day))

    def player_summary(self, key: str, p: dict | None = None) -> dict:
        p = p or self.players[key]
        return {"key": key, "name": f"{p['fn']} {p['ln']}", "nat": p["nat"], "pos": p["pos"],
                "pos2": p.get("pos2", []), "age": self.age(p["b"]), "b": p["b"], "abi": p["abi"],
                "pot": p["pot"], "h": p["h"], "w": p["w"], "wg": p.get("wg"), "cy": p.get("cy"),
                "tr": p.get("tr", []), "sq": p.get("sq")}

    def club_summary(self, key: str) -> dict:
        c = self.clubs[key]
        squad = [self.players[k] for k in self.squads.get(key, [])]
        mgr = self.managers.get(key)
        return {"key": key, "name": c["name"], "disp": c.get("disp"), "short": c.get("short"),
                "rating": c["rating"], "city": c.get("city"), "stadium": c.get("stadium"), "cap": c.get("cap"),
                "formation": c.get("formation"),
                "manager": ({"name": f"{mgr['fn']} {mgr['ln']}", **mgr} if mgr else None),
                "league": self.league_of_club.get(key), "squad_size": len(squad),
                "avg_abi": round(sum(p["abi"] for p in squad) / len(squad), 1) if squad else None}

    def league_summary(self, key: str) -> dict:
        lg = self.leagues[key]
        nat, _, name = key.split("|", 2)
        clubs = [k for k in self.clubs if k.startswith(f"{nat}|{name}|")]
        return {"key": key, **{k: v for k, v in lg.items()}, "club_keys": clubs}

    def search_clubs(self, query: str = "", nation: str | None = None, league: str | None = None,
                     limit: int = 30) -> list[dict]:
        q = query.lower().strip()
        out = []
        for k, c in self.clubs.items():
            nat, lname, _ = k.split("|", 2)
            if nation and nat != nation:
                continue
            if league and league.lower() not in lname.lower():
                continue
            if q and q not in c["name"].lower() and q not in (c.get("city") or "").lower():
                continue
            out.append(self.club_summary(k))
            if len(out) >= limit:
                break
        return out

    def search_players(self, query: str = "", club_key: str | None = None, nation: str | None = None,
                       position: str | None = None, min_abi: int | None = None, max_age: int | None = None,
                       limit: int = 50) -> list[dict]:
        q = query.lower().strip()
        keys = self.squads.get(club_key, []) if club_key else self.players.keys()
        out = []
        for k in keys:
            p = self.players[k]
            if nation and p["nat"] != nation:
                continue
            if position and p["pos"].lower() != position.lower():
                continue
            if min_abi is not None and p["abi"] < min_abi:
                continue
            if max_age is not None and self.age(p["b"]) > max_age:
                continue
            if q and q not in f"{p['fn']} {p['ln']}".lower():
                continue
            out.append(self.player_summary(k))
            if len(out) >= limit:
                break
        return out
