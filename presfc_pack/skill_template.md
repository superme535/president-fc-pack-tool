---
name: presfc-pack
description: Build or change President FC database edit packs (edit.json) - clubs, leagues, players, managers, nations, competitions, tier swaps, badges and portraits. Use when the user wants to create, edit, review or validate a President FC pack or database mod.
---

# President FC pack builder

All work goes through one command (it needs no extra packages):

```
{RUN} <command>
```

| Command | Use |
|---|---|
| `tools` | list every tool with its description (read this first) |
| `run SCRIPT.json` | run a JSON list of `{"tool": ..., "arguments": {...}}` steps in one session |
| `call TOOL '{json}' --pack PATH [--save]` | one tool call, for quick lookups |

Each command is a new process: a pack opened in one command is not open in the next. Put a whole sequence (open, edits, diff, validate, save) in one `run` script. Write scripts to a temporary file, not into the pack folder.

## Workflow

1. Look up exact keys with the `db_*` tools (`db_search_clubs`, `db_get_club`, `db_list_leagues`, `db_search_players`, `db_info`). Never guess keys or field names.
2. Find the pack with `pack_list`, or create one with `pack_create` (that creates the folder at once; do it in its own step).
3. Preview: run a script with `pack_open`, the edits (`pack_batch` is best for many), `pack_diff` and `pack_validate`, **without** `pack_save`. Nothing is written.
4. Show the user the diff in plain language and any warnings, and ask for their OK.
5. After the OK, run the same script with `pack_save` added at the end.
6. Tell the user to close and reopen the pack in the game's Editor (Editor & packs) and check its usability report.

## Rules

- Keys: club `nation|league|club`, league `nation|level|league`, player `nation|league|club|id`, manager = club key, nation = code.
- Limits: club rating 33-95, league rating 35-99, player ability/potential 1-99 with potential >= ability.
- `wg` is the weekly wage in whole euros (the game shows wg x 52 per year).
- New players get ids from 900000. Moving a player keeps his id.
- Only packs in the game's edits folder can be saved; Workshop packs are read-only.
- If a tool returns an error, fix the input; do not edit `edit.json` by hand.
