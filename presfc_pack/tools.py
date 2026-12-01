"""The tool set shared by every front-end (MCP server, CLI, HTTP API).

Each tool takes a dict of arguments and returns JSON-serialisable data, or raises RuleError.
State (the database and the open pack) lives in one Session per process.
"""
from __future__ import annotations

import copy

from .db import POSITIONS, Database
from .pack import Pack, create_pack, list_packs
from .rules import (ADD_REQUIRED, CLUB_FIELDS, COMP_KEYS, LEAGUE_FIELDS, MANAGER_FIELDS, NATION_FIELDS,
                    NEW_PLAYER_ID_START,
                    PLAYER_FIELDS, RuleError)

INSTRUCTIONS = (
    "Tools for building President FC database edit packs (edit.json). Workflow: db_* tools to find the exact "
    "keys of clubs, leagues and players; pack_open or pack_create; pack_* edits (kept in memory); pack_diff and "
    "pack_validate to review; pack_save to write. Show the user the diff and get their OK before pack_save. "
    "Only changed fields are stored. Keys: club 'nation|league|club', league 'nation|level|league', "
    "player 'nation|league|club|id'. New players get ids from 900000. Limits: club rating 33-95, league rating "
    "35-99, player abi/pot 1-99 with pot >= abi. The game's Editor readiness report is the final check."
)


class Session:
    def __init__(self):
        self._db: Database | None = None
        self.pack: Pack | None = None

    @property
    def db(self) -> Database:
        if self._db is None:
            self._db = Database()
        return self._db

    def need_pack(self) -> Pack:
        if not self.pack:
            raise RuleError("no pack is open; call pack_open or pack_create first")
        return self.pack


S = Session()


def _obj(props: dict, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


STR = {"type": "string"}
INT = {"type": "integer"}
FIELD_DOC = {
    "club": "Editable: " + ", ".join(CLUB_FIELDS) + ". home = {pat, p, s} (colours like #1B4FA0); badgeColors = "
            "2-3 colours; rival = official name of another club in the same nation (one-way; set both clubs "
            "for a mutual rivalry).",
    "league": "Editable: " + ", ".join(LEAGUE_FIELDS) + ". tieBreak 'h2h' = head-to-head first (default is goal difference).",
    "manager": "Editable (same as the game's Editor): " + ", ".join(MANAGER_FIELDS) + ". Key = the club key. "
               "tr = manager trait ids (db_info manager_traits); formation 0-10.",
    "nation": "Editable: " + ", ".join(NATION_FIELDS) + ". home/away = {pat, p, s}; tax = tax rate. "
              "Add cities with pack_add_city.",
    "player": "Editable: " + ", ".join(PLAYER_FIELDS) + f". Positions: {POSITIONS}. b = birth date YYYY-MM-DD; "
              "sk = skin tone 0-3; wg = weekly wage in EUR; cy = contract years; tr = trait ids (see db_info).",
}

TOOLS = {}


def tool(name, description, schema):
    def deco(fn):
        TOOLS[name] = {"fn": fn, "spec": {"name": name, "description": description, "inputSchema": schema}}
        return fn
    return deco


# ---------------- database ----------------
@tool("db_info", "Game database version, nations, traits and value limits.", _obj({}))
def db_info(a):
    db = S.db
    return {"db_version": db.version, "game_dir": db.game_dir, "start_date": db.start_date.isoformat(),
            "nations": {k: v.get("name") for k, v in db.nations.items()},
            "traits": sorted(db.traits), "positions": POSITIONS, "competitions": sorted(COMP_KEYS),
            "manager_traits": sorted(db.manager_traits),
            "limits": {"club.rating": [33, 95], "league.rating": [35, 99], "player.abi/pot": [1, 99],
                       "new_player_id_start": NEW_PLAYER_ID_START},
            "counts": {"clubs": len(db.clubs), "leagues": len(db.leagues), "players": len(db.players)},
            "fields": FIELD_DOC}


@tool("db_list_leagues", "List leagues of a nation (or all) with their keys.",
      _obj({"nation": {**STR, "description": "nation code like eng, cn"}}))
def db_list_leagues(a):
    nat = a.get("nation")
    return [{"key": k, **v} for k, v in S.db.leagues.items() if not nat or k.split("|")[0] == nat]


@tool("db_get_league", "One league with its settings and club keys.", _obj({"key": STR}, ["key"]))
def db_get_league(a):
    if a["key"] not in S.db.leagues:
        raise RuleError(f"unknown league key {a['key']!r}")
    return S.db.league_summary(a["key"])


@tool("db_search_clubs", "Search clubs by name/city, nation code or league name.",
      _obj({"query": STR, "nation": STR, "league": STR, "limit": INT}))
def db_search_clubs(a):
    return S.db.search_clubs(a.get("query", ""), a.get("nation"), a.get("league"), min(a.get("limit", 30), 200))


@tool("db_get_club", "One club with its full squad (official data).", _obj({"key": STR}, ["key"]))
def db_get_club(a):
    db = S.db
    if a["key"] not in db.clubs:
        raise RuleError(f"unknown club key {a['key']!r}")
    return {**db.club_summary(a["key"]), "squad": [db.player_summary(k) for k in db.squads.get(a["key"], [])]}


@tool("db_search_players", "Search players by name, club key, nation, position, minimum ability or maximum age.",
      _obj({"query": STR, "club_key": STR, "nation": STR, "position": STR, "min_abi": INT, "max_age": INT,
            "limit": INT}))
def db_search_players(a):
    return S.db.search_players(a.get("query", ""), a.get("club_key"), a.get("nation"), a.get("position"),
                               a.get("min_abi"), a.get("max_age"), min(a.get("limit", 50), 300))


# ---------------- packs ----------------
@tool("pack_list", "List edit packs: your own (writable) and subscribed Workshop packs (read-only).", _obj({}))
def pack_list(a):
    return list_packs()


@tool("pack_open", "Open a pack by folder path (from pack_list). Unsaved changes in the current pack are lost.",
      _obj({"path": STR}, ["path"]))
def pack_open(a):
    S.pack = Pack(S.db, a["path"])
    return S.pack.summary()


@tool("pack_create", "Create a new empty pack in the game's edits folder and open it.",
      _obj({"name": STR, "description": STR}, ["name"]))
def pack_create(a):
    path = create_pack(S.db, a["name"].strip() or "New pack", a.get("description", ""))
    S.pack = Pack(S.db, path)
    return S.pack.summary()


@tool("pack_show", "Summary and full contents of the open pack (including unsaved changes).", _obj({}))
def pack_show(a):
    p = S.need_pack()
    return {**p.summary(), "data": p.data}


@tool("pack_set_club", "Change fields of an official club. " + FIELD_DOC["club"],
      _obj({"key": STR, "changes": {"type": "object"}}, ["key", "changes"]))
def pack_set_club(a):
    return S.need_pack().set_club(a["key"], a["changes"])


@tool("pack_set_league", "Change fields of an official league. " + FIELD_DOC["league"],
      _obj({"key": STR, "changes": {"type": "object"}}, ["key", "changes"]))
def pack_set_league(a):
    return S.need_pack().set_league(a["key"], a["changes"])


@tool("pack_set_player", "Change fields of a player (official, or one added in this pack). " + FIELD_DOC["player"],
      _obj({"key": STR, "changes": {"type": "object"}}, ["key", "changes"]))
def pack_set_player(a):
    return S.need_pack().set_player(a["key"], a["changes"])


@tool("pack_add_player", "Add a new player to a club. Required: " + ", ".join(ADD_REQUIRED) + ". " + FIELD_DOC["player"],
      _obj({"club_key": STR, "player": {"type": "object"}}, ["club_key", "player"]))
def pack_add_player(a):
    return S.need_pack().add_player(a["club_key"], a["player"])


@tool("pack_set_nation", "Change a nation (key = nation code). " + FIELD_DOC["nation"],
      _obj({"key": STR, "changes": {"type": "object"}}, ["key", "changes"]))
def pack_set_nation(a):
    return S.need_pack().set_nation(a["key"], a["changes"])


@tool("pack_add_city", "Add a new city to a nation, with its map position (longitude, latitude).",
      _obj({"nation": STR, "name": STR, "lon": {"type": "number"}, "lat": {"type": "number"}},
           ["nation", "name", "lon", "lat"]))
def pack_add_city(a):
    return S.need_pack().add_city(a["nation"], a["name"], a["lon"], a["lat"])


@tool("pack_set_comp_name", "Rename a competition. Keys: " + ", ".join(COMP_KEYS) +
      ", or nat|<nation code>|main for a nation's main domestic cup.",
      _obj({"key": STR, "name": STR}, ["key", "name"]))
def pack_set_comp_name(a):
    return S.need_pack().set_comp_name(a["key"], a["name"])


@tool("pack_set_manager", "Change a club's manager (key = club key). " + FIELD_DOC["manager"],
      _obj({"key": STR, "changes": {"type": "object"}}, ["key", "changes"]))
def pack_set_manager(a):
    return S.need_pack().set_manager(a["key"], a["changes"])


@tool("pack_swap_clubs", "Swap two clubs between their divisions (tier swap). Undo with pack_remove section swaps, "
      "key = either club key.", _obj({"a": STR, "b": STR}, ["a", "b"]))
def pack_swap_clubs(a):
    return S.need_pack().swap_clubs(a["a"], a["b"])


@tool("pack_set_club_badge", "Use a local image file as a club's badge (converted to a 512x512 PNG on save).",
      _obj({"key": STR, "image_path": STR}, ["key", "image_path"]))
def pack_set_club_badge(a):
    return S.need_pack().set_image("badges", a["key"], a["image_path"])


@tool("pack_set_player_portrait", "Use a local image file as a player's portrait (key = player key or id).",
      _obj({"key": STR, "image_path": STR}, ["key", "image_path"]))
def pack_set_player_portrait(a):
    return S.need_pack().set_image("portraits", a["key"], a["image_path"])


@tool("pack_remove_player", "Delete a player from the database (official or added in this pack).",
      _obj({"key": STR}, ["key"]))
def pack_remove_player(a):
    return S.need_pack().remove_player(a["key"])


@tool("pack_move_player", "Move a player to another club (keeps his id and data). Returns his new player key.",
      _obj({"key": STR, "to_club": STR}, ["key", "to_club"]))
def pack_move_player(a):
    return S.need_pack().move_player(a["key"], a["to_club"])


@tool("pack_remove", "Undo a change: section clubs/leagues/nations/comps/managers/swaps/badges/portraits/players with key (and optional field; "
      "for an added city use field 'city:<name>'; removing a moved player's entry undoes the move), "
      "or section playerAdds with key 'club key|id'.",
      _obj({"section": STR, "key": STR, "field": STR}, ["section", "key"]))
def pack_remove(a):
    return S.need_pack().remove(a["section"], a["key"], a.get("field"))


@tool("pack_batch", "Apply many edits at once. Each op: {op: set_club|set_league|set_nation|add_city|set_comp_name|"
      "set_manager|swap_clubs|set_club_badge|set_player_portrait|set_player|add_player|remove_player|move_player|remove, ...same args as the single tools}. "
      "Stops at the first error and rolls back the whole batch.",
      _obj({"ops": {"type": "array", "items": {"type": "object"}}}, ["ops"]))
def pack_batch(a):
    p = S.need_pack()
    snapshot = copy.deepcopy(p.data)
    images = dict(p._pending_images)
    results = []
    try:
        for i, op in enumerate(a["ops"]):
            kind = op.get("op")
            if kind == "set_club":
                r = p.set_club(op["key"], op["changes"])
            elif kind == "set_league":
                r = p.set_league(op["key"], op["changes"])
            elif kind == "set_player":
                r = p.set_player(op["key"], op["changes"])
            elif kind == "add_player":
                r = p.add_player(op["club_key"], op["player"])
            elif kind == "set_nation":
                r = p.set_nation(op["key"], op["changes"])
            elif kind == "add_city":
                r = p.add_city(op["nation"], op["name"], op["lon"], op["lat"])
            elif kind == "set_comp_name":
                r = p.set_comp_name(op["key"], op["name"])
            elif kind == "set_manager":
                r = p.set_manager(op["key"], op["changes"])
            elif kind == "swap_clubs":
                r = p.swap_clubs(op["a"], op["b"])
            elif kind == "remove_player":
                r = p.remove_player(op["key"])
            elif kind == "move_player":
                r = p.move_player(op["key"], op["to_club"])
            elif kind == "set_club_badge":
                r = p.set_image("badges", op["key"], op["image_path"])
            elif kind == "set_player_portrait":
                r = p.set_image("portraits", op["key"], op["image_path"])
            elif kind == "remove":
                r = p.remove(op["section"], op["key"], op.get("field"))
            else:
                raise RuleError(f"unknown op {kind!r}")
            results.append({"i": i, "ok": True, "warnings": r.get("warnings", []),
                            **({"player_key": r["player_key"]} if "player_key" in r else {})})
    except (RuleError, KeyError) as e:
        p.data = snapshot
        p._pending_images = images
        raise RuleError(f"op {len(results)} failed, batch rolled back: {e}")
    return {"applied": len(results), "results": results}


@tool("pack_diff", "List changes versus the official database (or only unsaved ones with unsaved_only).",
      _obj({"unsaved_only": {"type": "boolean"}}))
def pack_diff(a):
    rows = S.need_pack().diff(against_saved=bool(a.get("unsaved_only")))
    return {"count": len(rows), "changes": rows}


@tool("pack_validate", "Check the whole open pack against the database and the game's limits.", _obj({}))
def pack_validate(a):
    return S.need_pack().validate()


@tool("pack_save", "Write the open pack to edit.json (keeps 3 backups). Ask the user before calling this.", _obj({}))
def pack_save(a):
    return S.need_pack().save()


@tool("pack_discard", "Drop unsaved changes in the open pack.", _obj({}))
def pack_discard(a):
    S.need_pack().discard()
    return S.pack.summary()


# ---------------- calling ----------------
EXPECTED_ERRORS = (RuleError, ValueError, KeyError, FileNotFoundError, OSError)


def call_tool(name: str, arguments: dict | None = None):
    """Run one tool. Returns the result, raises RuleError/ValueError/... for expected problems."""
    t = TOOLS.get(name)
    if not t:
        raise RuleError(f"unknown tool {name!r}; see the tool list")
    if arguments is not None and not isinstance(arguments, dict):
        raise RuleError("arguments must be a JSON object")
    return t["fn"](arguments or {})


def specs(fmt: str = "mcp") -> list:
    """Tool definitions for different LLM APIs: mcp, anthropic or openai."""
    out = []
    for t in TOOLS.values():
        s = t["spec"]
        if fmt == "mcp":
            out.append(s)
        elif fmt == "anthropic":
            out.append({"name": s["name"], "description": s["description"], "input_schema": s["inputSchema"]})
        elif fmt == "openai":
            out.append({"type": "function", "function": {"name": s["name"], "description": s["description"],
                                                          "parameters": s["inputSchema"]}})
        else:
            raise RuleError("format must be mcp, anthropic or openai")
    return out
