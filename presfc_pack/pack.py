"""Edit packs (edit.json): open, change, validate, diff and save.

Changes are made in memory and written only by save(). Only packs in the
game's own edits folder can be saved; Workshop packs are read-only.
"""
from __future__ import annotations

import copy
import datetime as dt
import glob
import json
import os
import re
import shutil
import tempfile
import uuid

from .db import Database, workshop_dirs
from .images import file_name, to_game_png
from .rules import (ADD_REQUIRED, CLUB_FIELDS, COMP_KEYS, KNOWN_DB_VERSIONS, LEAGUE_FIELDS, MANAGER_FIELDS,
                    NATION_FIELDS, NEW_PLAYER_ID_START, PLAYER_FIELDS, RuleError, _text, clean_fields, comp_status)

SECTIONS = ("clubs", "leagues", "nations", "comps", "managers", "swaps", "players", "playerAdds",
            "badges", "portraits")
IMAGE_DIRS = ("badges", "portraits", "logos")
KITS = ("home", "away")
ADD_ORDER = ["id", "fn", "ln", "nat", "pos", "b", "abi", "pot", "pos2", "h", "w", "tr", "sk", "wg", "cy"]
BACKUPS = 3


def edits_dir() -> str:
    return os.environ.get("PRESFC_EDITS_DIR") or os.path.join(
        os.path.expanduser("~"), "AppData", "LocalLow", "Komochigame", "President", "edits")


def _version_key(v: str):
    return [int(x) for x in re.findall(r"\d+", v or "")]


def list_packs() -> list[dict]:
    out = []
    roots = [(edits_dir(), "mine")] + [(w, "workshop") for w in workshop_dirs()]
    for root, origin in roots:
        for f in sorted(glob.glob(os.path.join(root, "*", "edit.json"))):
            try:
                meta = json.load(open(f, encoding="utf-8")).get("meta", {})
            except (OSError, ValueError):
                meta = {}
            out.append({"path": os.path.dirname(f), "origin": origin, "name": meta.get("name"),
                        "desc": meta.get("desc"), "gameVersion": meta.get("gameVersion"),
                        "dbVersion": meta.get("dbVersion"), "writable": origin == "mine"})
    return out


def latest_game_version() -> str | None:
    vs = [p["gameVersion"] for p in list_packs() if p.get("gameVersion")]
    return max(vs, key=_version_key) if vs else None


def _safe_folder(name: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "pack"
    if s.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?i)(COM|LPT)\d", s):
        s = "_" + s
    return s[:60]


def create_pack(db: Database, name: str, desc: str = "") -> str:
    root = edits_dir()
    os.makedirs(root, exist_ok=True)
    base = _safe_folder(name)
    path, n = os.path.join(root, base), 2
    while os.path.exists(path):
        path, n = os.path.join(root, f"{base} ({n})"), n + 1
    today = dt.date.today().isoformat()
    meta = {"name": name, "created": today, "modified": today}
    if desc:
        meta["desc"] = desc
    gv = latest_game_version()
    if gv:
        meta["gameVersion"] = gv
    meta.update({"dbVersion": db.version, "id": str(uuid.uuid4())})
    os.makedirs(path)
    with open(os.path.join(path, "edit.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"meta": meta}, f, ensure_ascii=False, indent=2)
    return path


class Pack:
    def __init__(self, db: Database, path: str):
        self.db = db
        self.path = os.path.abspath(path)
        self.file = os.path.join(self.path, "edit.json")
        with open(self.file, "rb") as f:
            self._raw = f.read()
        self.data = json.loads(self._raw)
        if not isinstance(self.data, dict):
            raise ValueError("edit.json is not an object")
        self._saved = copy.deepcopy(self.data)
        self._pending_images: dict[str, bytes] = {}

    # ---------------- state ----------------
    @property
    def meta(self) -> dict:
        return self.data.setdefault("meta", {})

    @property
    def in_edits_dir(self) -> bool:
        return os.path.normcase(os.path.dirname(self.path)) == os.path.normcase(os.path.abspath(edits_dir()))

    def write_block(self) -> str | None:
        """Reason the pack cannot be changed or saved, or None."""
        if not self.in_edits_dir:
            return "only packs in the game's edits folder can be changed (Workshop packs are read-only)"
        if self.db.version not in KNOWN_DB_VERSIONS:
            return f"game database {self.db.version} is not verified with this tool"
        pv = self.meta.get("dbVersion")
        if pv and pv != self.db.version:
            return f"pack was made for database {pv}, the game has {self.db.version}; update it in game first"
        return None

    def _check_write(self):
        block = self.write_block()
        if block:
            raise RuleError(block)

    @property
    def dirty(self) -> bool:
        return self.data != self._saved or bool(self._pending_images)

    def section(self, name) -> dict:
        return self.data.setdefault(name, {})

    def _prune(self, name):
        if name in self.data and not self.data[name]:
            del self.data[name]

    # ---------------- official values ----------------
    def _official_club(self, key) -> dict:
        c = self.db.clubs[key]
        colors = c.get("colors", {})
        return {"name": c.get("name"), "disp": c.get("disp"), "rating": c.get("rating"),
                "badgePattern": c.get("badgePattern"), "badgeSymbol": c.get("badgeSymbol"),
                "badgeColors": colors.get("badge"), "home": colors.get("home", {}), "rival": c.get("rival")}

    def _official(self, section, key) -> dict:
        if section == "clubs":
            return self._official_club(key)
        if section == "leagues":
            return self.db.leagues[key]
        if section == "managers":
            return self.db.managers[key]
        if section == "nations":
            n = self.db.nations[key]
            return {"home": n.get("kit", {}).get("home", {}), "away": n.get("kit", {}).get("away", {}),
                    "tax": n.get("tax")}
        return self.db.players[key]

    @staticmethod
    def _same(a, b):
        return (a.upper() == b.upper()) if isinstance(a, str) and isinstance(b, str) else a == b

    def _merge(self, section, key, cleaned):
        off = self._official(section, key)
        entry = dict(self.section(section).get(key, {}))
        for k, v in cleaned.items():
            if k in KITS:
                cur = dict(entry.get(k, {}))
                for sub, val in v.items():
                    if (off.get(k) or {}).get(sub) is not None and self._same((off.get(k) or {}).get(sub), val):
                        cur.pop(sub, None)
                    else:
                        cur[sub] = val
                entry.pop(k, None)
                if cur:
                    entry[k] = cur
            elif off.get(k) == v:
                entry.pop(k, None)          # same as official: keep the pack minimal
            else:
                entry[k] = v
        if entry:
            self.section(section)[key] = entry
        else:
            self.section(section).pop(key, None)
            self._prune(section)
        return entry

    # ---------------- edits ----------------
    def set_club(self, key: str, changes: dict) -> dict:
        self._check_write()
        if key not in self.db.clubs:
            raise RuleError(f"unknown club key {key!r} (use db_search_clubs)")
        cleaned, warn = clean_fields(CLUB_FIELDS, changes, self.db)
        if "rival" in cleaned:
            err = self._rival_problem(key, cleaned["rival"])
            if err:
                raise RuleError(err)
        return {"entry": self._merge("clubs", key, cleaned), "warnings": warn}

    def _rival_problem(self, key: str, rival: str) -> str | None:
        nat = key.split("|")[0]
        if rival == self.db.clubs[key]["name"]:
            return "a club cannot be its own rival"
        if not any(k.startswith(nat + "|") and c["name"] == rival for k, c in self.db.clubs.items()):
            return f"rival must be the official name of another club in {nat} (use db_search_clubs)"
        return None

    def set_league(self, key: str, changes: dict) -> dict:
        self._check_write()
        if key not in self.db.leagues:
            raise RuleError(f"unknown league key {key!r} (use db_list_leagues)")
        cleaned, warn = clean_fields(LEAGUE_FIELDS, changes, self.db)
        return {"entry": self._merge("leagues", key, cleaned), "warnings": warn}

    def set_nation(self, code: str, changes: dict) -> dict:
        self._check_write()
        if code not in self.db.nations:
            raise RuleError(f"unknown nation code {code!r} (see db_info)")
        cleaned, warn = clean_fields(NATION_FIELDS, changes, self.db)
        return {"entry": self._merge("nations", code, cleaned), "warnings": warn}

    def add_city(self, code: str, name: str, lon: float, lat: float) -> dict:
        self._check_write()
        if code not in self.db.nations:
            raise RuleError(f"unknown nation code {code!r}")
        _text(name, 1, 40, "city name")
        if not (isinstance(lon, (int, float)) and isinstance(lat, (int, float)) and -180 <= lon <= 180
                and -90 <= lat <= 90):
            raise RuleError("lon must be -180..180 and lat -90..90")
        entry = self.section("nations").setdefault(code, {})
        if name.lower() in self.db.cities.get(code, set()) or name in entry.get("addCities", []):
            raise RuleError(f"{code} already has a city called {name!r}")
        entry.setdefault("addCities", []).append(name)
        entry.setdefault("cityGeo", {})[name] = [round(float(lon), 6), round(float(lat), 6)]
        return {"entry": entry, "warnings": []}

    def set_comp_name(self, key: str, name: str) -> dict:
        self._check_write()
        status = comp_status(key, self.db)
        if status is None:
            raise RuleError(f"unknown competition key {key!r}; known: {sorted(COMP_KEYS)} "
                            "and nat|<nation code>|main for a nation's main cup")
        self.section("comps")[key] = _text(name, 1, 40, "competition name")
        warn = [] if status else [f"{key} is not yet verified in a game-saved pack; check it in game"]
        return {"entry": {key: name}, "warnings": warn}

    def set_manager(self, club_key: str, changes: dict) -> dict:
        self._check_write()
        if club_key not in self.db.managers:
            raise RuleError(f"{club_key!r} has no manager in the official database")
        cleaned, warn = clean_fields(MANAGER_FIELDS, changes, self.db)
        return {"entry": self._merge("managers", club_key, cleaned), "warnings": warn}

    def _swap_of(self, club_key):
        for pair in self.data.get("swaps", []):
            if club_key in pair:
                return pair
        return None

    def swap_clubs(self, a: str, b: str) -> dict:
        """Swap two clubs between their divisions (the Editor's tier swap)."""
        self._check_write()
        for k in (a, b):
            if k not in self.db.clubs:
                raise RuleError(f"unknown club key {k!r}")
            if self._swap_of(k):
                raise RuleError(f"{k} is already in a swap")
        if a == b or a.rsplit("|", 1)[0] == b.rsplit("|", 1)[0]:
            raise RuleError("the two clubs must be in different leagues")
        self.data.setdefault("swaps", []).append([a, b])
        warn = []
        if a.split("|")[0] != b.split("|")[0]:
            warn.append("the clubs are in different nations; check in game that this is allowed")
        return {"entry": [a, b], "warnings": warn}

    def _player_id_exists(self, pid: int) -> bool:
        if pid in self.db.player_key_by_id:
            return True
        return self._find_added(pid)[0] is not None

    def set_image(self, section: str, key: str, image_path: str) -> dict:
        """Set a club badge (section badges, key = club key) or a player portrait (section portraits,
        key = player key or id). The image becomes a 512x512 PNG in the pack folder on save."""
        self._check_write()
        if section == "badges":
            if key not in self.db.clubs:
                raise RuleError(f"unknown club key {key!r}")
        elif section == "portraits":
            pid = key.rpartition("|")[2]
            if not pid.isdigit() or not self._player_id_exists(int(pid)):
                raise RuleError(f"unknown player {key!r}")
            key = pid
        else:
            raise RuleError("section must be badges or portraits")
        try:
            png = to_game_png(image_path)
        except ValueError as e:
            raise RuleError(str(e))
        rel = f"{section}/{file_name(png)}"
        self._pending_images[rel] = png
        self.section(section)[key] = rel
        return {"entry": {key: rel}, "warnings": []}

    def _added(self, club_key, pid):
        for rec in self.data.get("playerAdds", {}).get(club_key, []):
            if rec.get("id") == pid:
                return rec
        return None

    def _find_added(self, pid):
        for club_key, lst in self.data.get("playerAdds", {}).items():
            for rec in lst:
                if rec.get("id") == pid:
                    return club_key, rec
        return None, None

    def _is_removed(self, key):
        return self.data.get("players", {}).get(key, {}).get("remove") is True

    def effective_player(self, key: str) -> dict:
        """Official record plus this pack's changes."""
        club_key, _, pid = key.rpartition("|")
        added = self._added(club_key, int(pid)) if pid.isdigit() else None
        if added is not None:
            return dict(added)
        if key not in self.db.players:
            raise RuleError(f"unknown player key {key!r}")
        if self._is_removed(key):
            raise RuleError(f"{key} is removed in this pack")
        return {**self.db.players[key], **self.section("players").get(key, {})}

    def remove_player(self, key: str) -> dict:
        """Delete a player: official players get {"remove": true}; players added in this pack are dropped."""
        self._check_write()
        club_key, _, pid = key.rpartition("|")
        if pid.isdigit() and self._added(club_key, int(pid)) is not None:
            return self.remove("playerAdds", key)
        if key not in self.db.players:
            raise RuleError(f"unknown player key {key!r}")
        self.section("players")[key] = {"remove": True}
        return {"entry": {"remove": True}, "warnings": []}

    def move_player(self, key: str, to_club: str) -> dict:
        """Move a player to another club, the way the game's Editor does (remove + re-add with the same id)."""
        self._check_write()
        if to_club not in self.db.clubs:
            raise RuleError(f"unknown club key {to_club!r}")
        club_key, _, pid = key.rpartition("|")
        if club_key == to_club:
            raise RuleError("the player is already at that club")
        rec = self.effective_player(key)
        if pid.isdigit() and self._added(club_key, int(pid)) is not None:
            self.remove("playerAdds", key)
        else:
            self.section("players")[key] = {"remove": True}
        rec = {k: rec[k] for k in ADD_ORDER if k in rec}
        self.section("playerAdds").setdefault(to_club, []).append(rec)
        return {"entry": rec, "player_key": f"{to_club}|{rec['id']}", "warnings": []}

    def set_player(self, key: str, changes: dict) -> dict:
        self._check_write()
        club_key, _, pid = key.rpartition("|")
        cleaned, warn = clean_fields(PLAYER_FIELDS, changes, self.db)
        added = self._added(club_key, int(pid)) if pid.isdigit() else None
        if added is not None:
            merged = {**added, **cleaned}
            self._check_abi_pot(merged)
            added.update(cleaned)
            return {"entry": added, "warnings": warn, "added_player": True}
        if key not in self.db.players:
            raise RuleError(f"unknown player key {key!r} (use db_search_players)")
        if self._is_removed(key):
            raise RuleError(f"{key} is removed or moved in this pack; edit it at its new club")
        merged = {**self.db.players[key], **self.section("players").get(key, {}), **cleaned}
        self._check_abi_pot(merged)
        return {"entry": self._merge("players", key, cleaned), "warnings": warn}

    @staticmethod
    def _check_abi_pot(p):
        if p.get("pot", 0) < p.get("abi", 0):
            raise RuleError(f"pot ({p.get('pot')}) cannot be lower than abi ({p.get('abi')})")

    def next_player_id(self) -> int:
        ids = [r.get("id", 0) for lst in self.data.get("playerAdds", {}).values() for r in lst
               if r.get("id", 0) >= NEW_PLAYER_ID_START]
        return max([NEW_PLAYER_ID_START - 1] + ids) + 1

    def add_player(self, club_key: str, player: dict) -> dict:
        self._check_write()
        if club_key not in self.db.clubs:
            raise RuleError(f"unknown club key {club_key!r} (use db_search_clubs)")
        missing = [k for k in ADD_REQUIRED if k not in player]
        if missing:
            raise RuleError(f"missing fields for a new player: {missing}")
        cleaned, warn = clean_fields(PLAYER_FIELDS, {k: v for k, v in player.items() if k != "id"}, self.db)
        self._check_abi_pot(cleaned)
        full = {"id": self.next_player_id(), **cleaned}
        rec = {k: full[k] for k in ADD_ORDER if k in full}
        self.section("playerAdds").setdefault(club_key, []).append(rec)
        size = len(self.db.squads.get(club_key, [])) + len(self.data["playerAdds"][club_key])
        if size > 45:
            warn.append(f"{club_key} now has {size} players; official squads have 25-45")
        return {"entry": rec, "player_key": f"{club_key}|{rec['id']}", "warnings": warn}

    def remove(self, section: str, key: str, field: str | None = None) -> dict:
        """Remove an override (or one field of it), or an added player (section playerAdds, key club|id)."""
        self._check_write()
        if section == "playerAdds":
            club_key, _, pid = key.rpartition("|")
            lst = self.data.get("playerAdds", {}).get(club_key, [])
            keep = [r for r in lst if str(r.get("id")) != pid]
            if len(keep) == len(lst):
                raise RuleError(f"no added player {key!r}")
            if keep:
                self.data["playerAdds"][club_key] = keep
            else:
                self.data["playerAdds"].pop(club_key)
                self._prune("playerAdds")
            return {"removed": key}
        if section not in SECTIONS:
            raise RuleError(f"section must be one of {list(SECTIONS)}")
        if section == "swaps":
            pair = self._swap_of(key)
            if not pair:
                raise RuleError(f"{key!r} is not in a swap")
            self.data["swaps"].remove(pair)
            self._prune("swaps")
            return {"removed": f"swap {pair[0]} <> {pair[1]}"}
        sec = self.data.get(section, {})
        if section == "portraits":
            key = key.rpartition("|")[2]
        if key not in sec:
            raise RuleError(f"{section} has no change for {key!r}")
        if section in ("comps", "badges", "portraits"):
            if section == "portraits":
                key = key.rpartition("|")[2]
                if key not in sec:
                    raise RuleError(f"portraits has no image for {key!r}")
            del sec[key]
        elif section == "nations" and field and field.startswith("city:"):
            city = field[5:]
            if city not in sec[key].get("addCities", []):
                raise RuleError(f"{key} has no added city {city!r}")
            sec[key]["addCities"].remove(city)
            sec[key].get("cityGeo", {}).pop(city, None)
            for f in ("addCities", "cityGeo"):
                if f in sec[key] and not sec[key][f]:
                    del sec[key][f]
            if not sec[key]:
                del sec[key]
        elif field:
            if field not in sec[key]:
                raise RuleError(f"{key!r} has no changed field {field!r}")
            del sec[key][field]
            if not sec[key]:
                del sec[key]
        else:
            if section == "players" and sec[key].get("remove") is True:
                pid = int(key.rpartition("|")[2])
                moved_to, _ = self._find_added(pid)
                if moved_to:                       # undo a move: drop the copy at the new club
                    self.remove("playerAdds", f"{moved_to}|{pid}")
            del sec[key]
        self._prune(section)
        return {"removed": f"{section}:{key}" + (f".{field}" if field else "")}

    # ---------------- review ----------------
    def summary(self) -> dict:
        d = self.data
        return {"path": self.path, "meta": self.meta, "dirty": self.dirty, "writable": self.write_block() is None,
                "write_block": self.write_block(),
                "counts": {"clubs": len(d.get("clubs", {})), "leagues": len(d.get("leagues", {})),
                           "nations": len(d.get("nations", {})), "comps": len(d.get("comps", {})),
                           "managers": len(d.get("managers", {})), "swaps": len(d.get("swaps", [])),
                           "badges": len(d.get("badges", {})), "portraits": len(d.get("portraits", {})),
                           "players": len(d.get("players", {})),
                           "playerAdds": sum(len(v) for v in d.get("playerAdds", {}).values())},
                "other_sections": sorted(k for k in d if k not in ("meta",) + SECTIONS)}

    def diff(self, against_saved: bool = False) -> list[dict]:
        """Every change in the pack versus the official database (or only those not yet saved)."""
        rows = []
        base = self._saved if against_saved else {}
        known = {"clubs": self.db.clubs, "leagues": self.db.leagues, "nations": self.db.nations,
                 "managers": self.db.managers, "players": self.db.players}
        for section in ("clubs", "leagues", "nations", "managers", "players"):
            for key, entry in self.data.get(section, {}).items():
                off = self._official(section, key) if key in known[section] else {}
                old_entry = base.get(section, {}).get(key, {}) if against_saved else {}
                if section == "players" and entry.get("remove") is True:
                    if not (against_saved and old_entry.get("remove")):
                        pid = int(key.rpartition("|")[2])
                        moved_to, _ = self._find_added(pid)
                        p = self.db.players.get(key, {})
                        rows.append({"section": "players", "key": key, "field": "moved" if moved_to else "removed",
                                     "official": f"{p.get('fn')} {p.get('ln')}",
                                     "new": f"moved to {moved_to}" if moved_to else "deleted"})
                    continue
                for k, v in entry.items():
                    if against_saved and old_entry.get(k) == v:
                        continue
                    official = off.get(k)
                    if section == "players" and k == "pot" and official is not None:
                        # the game treats database potential as its own ("系统"); a pack value pins it
                        official = f"set by the game (database value {official})"
                    rows.append({"section": section, "key": key, "field": k, "official": official, "new": v})
        for section in ("badges", "portraits"):
            for key, rel in self.data.get(section, {}).items():
                if not (against_saved and base.get(section, {}).get(key) == rel):
                    rows.append({"section": section, "key": key, "field": "image", "official": None, "new": rel})
        old_swaps = base.get("swaps", []) if against_saved else []
        for pair in self.data.get("swaps", []):
            if pair not in old_swaps:
                rows.append({"section": "swaps", "key": " <> ".join(pair), "field": "division",
                             "official": [k.split("|")[1] for k in pair],
                             "new": [pair[1].split("|")[1], pair[0].split("|")[1]]})
        for key, name in self.data.get("comps", {}).items():
            if not (against_saved and base.get("comps", {}).get(key) == name):
                rows.append({"section": "comps", "key": key, "field": "name", "official": None, "new": name})
        for club_key, lst in self.data.get("playerAdds", {}).items():
            old = {r.get("id"): r for r in base.get("playerAdds", {}).get(club_key, [])} if against_saved else {}
            for r in lst:
                if old.get(r.get("id")) != r:
                    moved = r.get("id", 0) < NEW_PLAYER_ID_START
                    rows.append({"section": "playerAdds", "key": f"{club_key}|{r.get('id')}",
                                 "field": "moved in" if moved else "*", "official": None, "new": r})
        return rows

    def validate(self) -> dict:
        errors, warnings = [], []
        block = self.write_block()
        if block:
            warnings.append(block)
        specs = {"clubs": (CLUB_FIELDS, self.db.clubs), "leagues": (LEAGUE_FIELDS, self.db.leagues),
                 "nations": (NATION_FIELDS, self.db.nations), "managers": (MANAGER_FIELDS, self.db.managers),
                 "players": (PLAYER_FIELDS, self.db.players)}
        removed_ids = set()
        for section, (spec, known) in specs.items():
            for key, entry in self.data.get(section, {}).items():
                if key not in known:
                    errors.append(f"{section}: {key!r} does not exist in database {self.db.version}")
                    continue
                if section == "players" and "remove" in entry:
                    if entry != {"remove": True}:
                        errors.append(f"players: {key}: a removed player must have only \"remove\": true")
                    removed_ids.add(self.db.players[key]["id"])
                    continue
                for k, v in entry.items():
                    if section == "nations" and k in ("addCities", "cityGeo"):
                        continue
                    if k not in spec:
                        warnings.append(f"{section}: {key} field {k!r} is not handled by this tool (kept as is)")
                        continue
                    try:
                        _, w = clean_fields(spec, {k: v}, self.db)
                        warnings += [f"{section}: {key}: {x}" for x in w]
                    except RuleError as e:
                        errors.append(f"{section}: {key}: {e}")
                if section == "clubs" and isinstance(entry.get("rival"), str):
                    err = self._rival_problem(key, entry["rival"])
                    if err:
                        errors.append(f"clubs: {key}: {err}")
                if section == "players":
                    p = {**self.db.players[key], **entry}
                    if p["pot"] < p["abi"]:
                        errors.append(f"players: {key}: pot {p['pot']} < abi {p['abi']}")
                if section == "nations":
                    cities, geo = entry.get("addCities", []), entry.get("cityGeo", {})
                    if set(cities) != set(geo):
                        errors.append(f"nations: {key}: addCities and cityGeo must list the same cities")
                    for c, ll in geo.items():
                        if not (isinstance(ll, list) and len(ll) == 2 and -180 <= ll[0] <= 180 and -90 <= ll[1] <= 90):
                            errors.append(f"nations: {key}: cityGeo {c!r} must be [lon, lat]")
        swapped = []
        for pair in self.data.get("swaps", []):
            if not (isinstance(pair, list) and len(pair) == 2):
                errors.append(f"swaps: {pair!r} must be a pair of club keys")
                continue
            for k in pair:
                if k not in self.db.clubs:
                    errors.append(f"swaps: unknown club {k!r}")
                if k in swapped:
                    errors.append(f"swaps: {k} is in more than one swap")
                swapped.append(k)
        errors += self._check_promotion(warnings)
        for key, name in self.data.get("comps", {}).items():
            status = comp_status(key, self.db)
            if status is None:
                errors.append(f"comps: unknown competition {key!r}")
            elif not isinstance(name, str) or not name.strip():
                errors.append(f"comps: {key}: name must be text")
            elif not status:
                warnings.append(f"comps: {key} is not yet verified in a game-saved pack; check it in game")
        seen = set()
        squad_delta: dict[str, int] = {}
        for key, entry in self.data.get("players", {}).items():
            if entry.get("remove") is True:
                ck = key.rpartition("|")[0]
                squad_delta[ck] = squad_delta.get(ck, 0) - 1
        for club_key, lst in self.data.get("playerAdds", {}).items():
            if club_key not in self.db.clubs:
                errors.append(f"playerAdds: club {club_key!r} does not exist")
            squad_delta[club_key] = squad_delta.get(club_key, 0) + len(lst)
            for r in lst:
                pid = r.get("id")
                if not isinstance(pid, int):
                    errors.append(f"playerAdds: {club_key}: id {pid!r} must be a number")
                elif pid < NEW_PLAYER_ID_START:
                    if pid not in removed_ids:
                        errors.append(f"playerAdds: {club_key}|{pid}: ids below {NEW_PLAYER_ID_START} are only for "
                                      "moved official players, and the player must be removed from the old club")
                if pid in seen:
                    errors.append(f"playerAdds: duplicate id {pid}")
                seen.add(pid)
                missing = [k for k in ADD_REQUIRED if k not in r]
                if missing:
                    errors.append(f"playerAdds: {club_key}|{pid}: missing {missing}")
                try:
                    _, w = clean_fields(PLAYER_FIELDS, {k: v for k, v in r.items() if k != "id"}, self.db)
                    warnings += [f"playerAdds: {club_key}|{pid}: {x}" for x in w]
                except RuleError as e:
                    errors.append(f"playerAdds: {club_key}|{pid}: {e}")
                if r.get("pot", 0) < r.get("abi", 0):
                    errors.append(f"playerAdds: {club_key}|{pid}: pot < abi")
        for ck, delta in squad_delta.items():
            size = len(self.db.squads.get(ck, [])) + delta
            if not 25 <= size <= 45:
                warnings.append(f"{ck}: squad would have {size} players (official squads: 25-45)")
        referenced = set()
        for section in ("badges", "portraits"):
            for key, rel in self.data.get(section, {}).items():
                referenced.add(os.path.normcase(os.path.normpath(rel)))
                if section == "badges" and key not in self.db.clubs:
                    errors.append(f"badges: unknown club {key!r}")
                if section == "portraits" and not (str(key).isdigit() and self._player_id_exists(int(key))):
                    errors.append(f"portraits: unknown player id {key!r}")
                if (not isinstance(rel, str) or rel.startswith(("/", "\\")) or ".." in rel.replace("\\", "/").split("/")
                        or not rel.lower().endswith(".png")):
                    errors.append(f"{section}: {key}: bad image path {rel!r}")
                elif rel not in self._pending_images and not os.path.exists(os.path.join(self.path, rel)):
                    errors.append(f"{section}: image for {key} is missing: {rel}")
        for d in IMAGE_DIRS:
            folder = os.path.join(self.path, d)
            if os.path.isdir(folder):
                for f in os.listdir(folder):
                    rel = os.path.normcase(os.path.normpath(f"{d}/{f}"))
                    if rel not in referenced:
                        warnings.append(f"unused file {d}/{f} (not referenced by edit.json; it would be shared "
                                        "with the pack)")
        return {"ok": not errors, "errors": errors, "warnings": sorted(set(warnings)),
                "note": "Final check: open the pack in the game's Editor and read its readiness report."}

    def _check_promotion(self, warnings) -> list:
        """Within a nation, promotion from level n+1 should match relegation from level n (one league per level)."""
        errors = []
        eff = {k: {**v, **self.data.get("leagues", {}).get(k, {})} for k, v in self.db.leagues.items()}
        by_level: dict[tuple, list] = {}
        off_level: dict[tuple, list] = {}
        for k, v in eff.items():
            by_level.setdefault((k.split("|")[0], v["level"]), []).append(v)
            off_level.setdefault((k.split("|")[0], v["level"]), []).append(self.db.leagues[k])
        touched = {k.split("|")[0] for k in self.data.get("leagues", {})}
        for (nat, level), lst in by_level.items():
            below = by_level.get((nat, level + 1))
            if nat not in touched or len(lst) != 1 or not below or len(below) != 1:
                continue
            up, down = below[0].get("promotion", 0), lst[0].get("relegation", 0)
            # official data is not always equal (play-off winners go up too), so compare the balance
            off_up = off_level[(nat, level + 1)][0].get("promotion", 0)
            off_down = off_level[(nat, level)][0].get("relegation", 0)
            if down - up != off_down - off_up:
                warnings.append(f"leagues: {nat} level {level} now relegates {down} (was {off_down}) but level "
                                f"{level + 1} promotes {up} (was {off_up}); change both by the same amount")
            for v in (lst[0], below[0]):
                if v.get("promotion", 0) + v.get("relegation", 0) > v.get("clubs", 99):
                    errors.append(f"leagues: {v['name']}: promotion + relegation exceed its {v['clubs']} clubs")
        return errors

    # ---------------- save ----------------
    def save(self) -> dict:
        self._check_write()
        result = self.validate()
        if not result["ok"]:
            raise RuleError("pack has errors; fix them before saving: " + "; ".join(result["errors"][:5]))
        with open(self.file, "rb") as f:
            if f.read() != self._raw:
                raise RuleError("edit.json changed on disk since it was opened (saved in game?); reopen the pack")
        saved_data = copy.deepcopy(self.data)
        saved_data.setdefault("meta", {})["modified"] = dt.date.today().isoformat()
        raw = (json.dumps(saved_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        created_images = []
        fd, tmp = tempfile.mkstemp(dir=self.path, prefix=".edit-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            for rel, png in self._pending_images.items():
                section, name = rel.split("/", 1)
                if rel not in saved_data.get(section, {}).values():
                    continue
                folder = os.path.join(self.path, section)
                os.makedirs(folder, exist_ok=True)
                dest = os.path.join(folder, name)
                try:
                    image = open(dest, "xb")
                except FileExistsError:
                    with open(dest, "rb") as f:
                        if f.read() != png:
                            raise RuleError(f"existing image does not match pending image: {rel}")
                else:
                    created_images.append(dest)
                    with image:
                        image.write(png)
            with open(self.file, "rb") as f:
                if f.read() != self._raw:
                    raise RuleError("edit.json changed on disk during save; reopen the pack")
            for i in range(BACKUPS, 1, -1):
                src = f"{self.file}.bak{i - 1}"
                if os.path.exists(src):
                    os.replace(src, f"{self.file}.bak{i}")
            shutil.copy2(self.file, f"{self.file}.bak1")
            os.replace(tmp, self.file)
        except (OSError, RuleError) as error:
            cleanup_errors = []
            for dest in created_images:
                try:
                    os.unlink(dest)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    cleanup_errors.append(str(exc))
            if cleanup_errors:
                raise RuleError(f"save failed: {error}; could not remove new images: {'; '.join(cleanup_errors)}") from error
            raise
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self._pending_images.clear()
        self._raw = raw
        self._saved = saved_data
        self.data = copy.deepcopy(saved_data)
        return {"saved": self.file, "backup": f"{self.file}.bak1", "warnings": result["warnings"]}

    def discard(self):
        self.data = copy.deepcopy(self._saved)
        self._pending_images.clear()
