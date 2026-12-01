"""Field rules for edit-pack sections.

`verified` means the field was seen in a pack saved by the game's own Editor.
Unverified fields use the same name as the official database and the game's
pack classes, but should be checked in game before a pack is published.
"""
from __future__ import annotations

import datetime as dt
import re

from .db import POSITIONS, Database

KNOWN_DB_VERSIONS = {"2026.22"}
NEW_PLAYER_ID_START = 900000
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class RuleError(ValueError):
    pass


def _int(v, lo, hi, name):
    if isinstance(v, bool) or not isinstance(v, int):
        raise RuleError(f"{name} must be a whole number")
    if not lo <= v <= hi:
        raise RuleError(f"{name} must be between {lo} and {hi}")
    return v


def _text(v, lo, hi, name):
    if not isinstance(v, str) or not lo <= len(v.strip()) <= hi or v != v.strip():
        raise RuleError(f"{name} must be {lo}-{hi} characters without leading or trailing spaces")
    if any(ord(c) < 32 for c in v):
        raise RuleError(f"{name} contains control characters")
    return v


def _hex(v, name):
    if not isinstance(v, str) or not HEX.match(v):
        raise RuleError(f"{name} must be a colour like #1B4FA0")
    return v.upper()


def _date(v, lo: dt.date, hi: dt.date, name):
    try:
        d = dt.date.fromisoformat(v)
    except (TypeError, ValueError):
        raise RuleError(f"{name} must be a date like 2005-07-01")
    if not lo <= d <= hi:
        raise RuleError(f"{name} must be between {lo} and {hi}")
    return d.isoformat()


# ----------------------------------------------------------------------------- #
# field specs: name -> (checker(value, db) -> cleaned value, verified)
# ----------------------------------------------------------------------------- #
def _birth_bounds(db: Database):
    s = db.start_date
    return dt.date(s.year - 45, s.month, s.day) + dt.timedelta(days=1), dt.date(s.year - 15, s.month, s.day)


def _positions(v, db, name="pos2"):
    """Replaces the whole list; [] clears it."""
    if not isinstance(v, list) or len(v) > 3 or any(x not in POSITIONS for x in v) or len(set(v)) != len(v):
        raise RuleError(f"{name} must be a list of up to 3 different positions from {POSITIONS}")
    return v


def _traits(v, db):
    if not isinstance(v, list) or len(v) > 4 or len(set(v)) != len(v):
        raise RuleError("tr must be a list of up to 4 different trait ids")
    bad = [x for x in v if x not in db.traits]
    if bad:
        raise RuleError(f"unknown traits: {bad}")
    return v


CLUB_FIELDS = {
    "name": (lambda v, db: _text(v, 1, 40, "name"), True),
    "disp": (lambda v, db: _text(v, 1, 24, "disp"), True),
    "rating": (lambda v, db: _int(v, 33, 95, "rating"), True),
    "badgePattern": (lambda v, db: _int(v, *db.badge_pattern_range, "badgePattern"), True),
    "badgeSymbol": (lambda v, db: _int(v, *db.badge_symbol_range, "badgeSymbol"), True),
    "badgeColors": (lambda v, db: _colors(v), True),
    "home": (lambda v, db: _kit(v, "home", db.kit_pattern_range), True),
    # official name of another club in the same nation (checked in Pack.set_club / validate)
    "rival": (lambda v, db: _text(v, 1, 60, "rival"), True),
}

LEAGUE_FIELDS = {
    "name": (lambda v, db: _text(v, 1, 40, "name"), True),
    "rating": (lambda v, db: _int(v, 35, 99, "rating"), True),
    "tieBreak": (lambda v, db: _choice(v, {"h2h"}, "tieBreak"), True),
    "promotion": (lambda v, db: _int(v, 0, 10, "promotion"), True),
    "relegation": (lambda v, db: _int(v, 0, 10, "relegation"), True),
}


def _manager_traits(v, db):
    if not isinstance(v, list) or len(v) > 4 or len(set(v)) != len(v):
        raise RuleError("tr must be a list of up to 4 different manager trait ids")
    bad = [x for x in v if x not in db.manager_traits]
    if bad:
        raise RuleError(f"unknown manager traits: {bad} (see db_info manager_traits)")
    return v



MANAGER_FIELDS = {
    "fn": (lambda v, db: _text(v, 1, 30, "fn"), True),
    "ln": (lambda v, db: _text(v, 1, 30, "ln"), True),
    "rating": (lambda v, db: _int(v, 1, 99, "rating"), True),
    "formation": (lambda v, db: _int(v, 0, 10, "formation"), True),
    "tr": (lambda v, db: _manager_traits(v, db), True),
}
# The game's Editor only lets these manager fields change; the others in managers.json stay official.

PLAYER_FIELDS = {
    "fn": (lambda v, db: _text(v, 1, 30, "fn"), True),
    "ln": (lambda v, db: _text(v, 1, 30, "ln"), True),
    "nat": (lambda v, db: _nation(v, db), True),
    "b": (lambda v, db: _date(v, *_birth_bounds(db), "b"), True),
    "abi": (lambda v, db: _int(v, 1, 99, "abi"), True),
    "pot": (lambda v, db: _int(v, 1, 99, "pot"), True),
    "pos": (lambda v, db: _choice(v, set(POSITIONS), "pos"), True),
    "h": (lambda v, db: _int(v, 150, 215, "h"), True),
    "w": (lambda v, db: _int(v, 45, 130, "w"), True),
    "sk": (lambda v, db: _int(v, 0, 3, "sk"), True),
    "pos2": (lambda v, db: _positions(v, db), True),
    "tr": (lambda v, db: _traits(v, db), True),
    "wg": (lambda v, db: _int(v, 0, 2_000_000, "wg (weekly wage, whole EUR; yearly = wg x 52)"), True),
    "cy": (lambda v, db: _int(v, 1, 5, "cy (contract years)"), True),
}
ADD_REQUIRED = ["fn", "ln", "nat", "pos", "b", "abi", "pot", "h", "w", "sk"]


def _choice(v, allowed, name):
    if v not in allowed:
        raise RuleError(f"{name} must be one of {sorted(allowed)}")
    return v


def _nation(v, db):
    if v not in db.nations:
        raise RuleError(f"unknown nation code {v!r}")
    return v


def _colors(v):
    if not isinstance(v, list) or not 2 <= len(v) <= 3:
        raise RuleError("badgeColors must be a list of 2-3 colours")
    return [_hex(x, "badgeColors") for x in v]


def _kit(v, name, pat_range=(0, 20)):
    if not isinstance(v, dict) or not v or set(v) - {"pat", "p", "s"}:
        raise RuleError(f"{name} must be an object with pat (pattern number), p (primary) and/or s (secondary) colour")
    out = {}
    for k, x in v.items():
        out[k] = _int(x, *pat_range, f"{name}.pat") if k == "pat" else _hex(x, f"{name}.{k}")
    return out


NATION_FIELDS = {
    "home": (lambda v, db: _kit(v, "home", db.kit_pattern_range), True),
    "away": (lambda v, db: _kit(v, "away", db.kit_pattern_range), True),
    "tax": (lambda v, db: _int(v, 0, 10, "tax (tax rate setting; range not confirmed)"), True),
}

NAT_CUP = re.compile(r"^nat\|([a-z]{2,4})\|main$")     # a nation's main domestic cup


def comp_status(key: str, db) -> bool | None:
    """True = verified key, False = known but unverified, None = unknown."""
    m = NAT_CUP.match(key)
    if m:
        return True if m.group(1) in db.nations else None
    return COMP_KEYS.get(key)


# competition key -> verified in a game-saved pack
COMP_KEYS = {"euro|ucl": True, "euro|uel": True, "cont|acl": True, "euro|uecl": False, "euro|usc": False,
             "cont|libertadores": False, "cont|cafcl": False, "cont|concacaf": False, "world|cwc": False}


def clean_fields(spec: dict, changes: dict, db: Database) -> tuple[dict, list[str]]:
    """Check each field; return cleaned values and warnings. Raises RuleError."""
    if not isinstance(changes, dict) or not changes:
        raise RuleError("changes must be a non-empty object")
    out, warn = {}, []
    for k, v in changes.items():
        if k not in spec:
            raise RuleError(f"field {k!r} is not editable here; editable: {sorted(spec)}")
        check, verified = spec[k]
        out[k] = check(v, db)
        if not verified:
            warn.append(f"{k} is not yet verified in a game-saved pack; check it in game")
    return out, warn
