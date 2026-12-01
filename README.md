# President FC pack tool (prototype)

Build **database edit packs** for President FC through the command line, MCP, a client skill or a local HTTP API. The tool writes the `edit.json` format used by the game. Open generated packs in the game to check their readiness before sharing them.

Unofficial, not affiliated with Komochigame. Prototype: test packs in game before sharing them.

## What it can do

| Area | Tools |
|---|---|
| Read the official database | `db_info`, `db_list_leagues`, `db_get_league`, `db_search_clubs`, `db_get_club`, `db_search_players` |
| Packs | `pack_list`, `pack_create`, `pack_open`, `pack_show` |
| Edit | `pack_set_club`, `pack_set_league`, `pack_set_nation`, `pack_add_city`, `pack_set_comp_name`, `pack_set_manager`, `pack_swap_clubs`, `pack_set_club_badge`, `pack_set_player_portrait`, `pack_set_player`, `pack_add_player`, `pack_move_player`, `pack_remove_player`, `pack_remove`, `pack_batch` |
| Review and write | `pack_diff`, `pack_validate`, `pack_save`, `pack_discard` |

- `pack_create` immediately creates a folder and an empty `edit.json`. Edits stay in memory until `pack_save`. Use `pack_diff` to review them first.
- Only changed fields are stored. Setting a field back to the official value removes it from the pack.
- `pack_batch` applies many edits at once and rolls back the whole batch if one fails.
- Saving keeps three backups and checks whether the pack changed on disk. If writing edit.json fails, the tool removes images added in that attempt and retains pending edits for retry.
- Workshop packs are read-only. Only packs in the game's `edits` folder can be changed.

### Editable fields

| Section | Key | Fields |
|---|---|---|
| Clubs | `nation\|league\|club` | `name`, `disp`, `rating` (33–95), `badgePattern`, `badgeSymbol`, `badgeColors`, `home {pat, p, s}`, `rival` (official name of another club in the same nation; one-way) |
| Leagues | `nation\|level\|league` | `name`, `rating` (35–99), `tieBreak` (`h2h` = head-to-head first), `promotion`, `relegation` (warns if the balance between two levels changes) |
| Managers | club key | `fn`, `ln`, `rating` (1–99), `formation` (0–10), `tr` (manager traits): the same fields the game's Editor allows |
| Tier swaps | pair of club keys | the two clubs swap divisions ("级别对调") |
| Nations | nation code | `home`/`away` kits `{pat, p, s}`, new cities with map position, `tax` (tax rate; range not confirmed) |
| Competitions | `euro\|ucl`, `euro\|uel`, `cont\|acl` (verified); `euro\|uecl`, `euro\|usc`, `cont\|libertadores`, `cont\|cafcl`, `cont\|concacaf`, `world\|cwc`; a nation's main cup `nat\|<nation>\|main` (verified) | new name |
| Images | badges: club key; portraits: player id | any common image → 512×512 PNG on save, metadata removed (needs Pillow; without it the file must already be a 512×512 PNG). Competition and league logos cannot be set (the game's Editor does not save them either) |
| Players | `nation\|league\|club\|id` | `fn`, `ln`, `nat`, `b`, `abi`/`pot` (1–99, pot ≥ abi), `pos`, `h`, `w`, `sk`, `tr`, `cy`, `wg` (weekly wage in whole euros; the Editor shows wg × 52 per year), `pos2` (replaces the whole list; `[]` clears it) |
| Remove / move player | player key | delete = `{"remove": true}`; move = delete + re-add at the new club with the same id, like the game's Editor |
| New players | club key | same fields; required `fn ln nat pos b abi pot h w sk`; ids from 900000 |

Locked in the game's Editor, so not offered here: a club's parent club (B teams) and league structure ("coming in a later version"; it affects world generation).

Not supported yet: other domestic cups, cup rules, history, events. `pack_validate` also warns about image files in the pack folder that `edit.json` does not use, because they would be shared with the pack.

## Ways to connect

The source version requires Python 3.10+ and the Steam game. Pillow enables image conversion. Replace <tool> with the path to your copy of the tool. Writes require game database 2026.22.

The Windows x64 build includes Python and Pillow. Keep _internal next to PresidentFC-PackTool.exe. Run PresidentFC-PackTool.exe setup for connection commands or PresidentFC-PackTool.exe tools to list commands.

All four ways use the same tools, rules and checks.

| Way | Best for | Start |
|---|---|---|
| MCP server | Claude Desktop, Claude Code, Cursor and other MCP clients | `python <tool>\run_server.py` |
| Claude Code skill | Claude Code without MCP setup | `python <tool>\presfc.py install-skill` |
| Command line | scripts, people, any agent that can run commands | `python <tool>\presfc.py run script.json` |
| Local HTTP API | other LLM apps (OpenAI-style function calling, web UIs, local models) | `python <tool>\presfc.py serve-http` |

### MCP server

**Claude Code**

```powershell
claude mcp add presfc-pack -- python "<tool>\run_server.py"
```

**Claude Desktop**: add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "presfc-pack": {
      "command": "python",
      "args": ["<tool>\\run_server.py"]
    }
  }
}
```

**Codex** (OpenAI Codex CLI / app)

```powershell
codex mcp add presfc-pack -- python "<tool>\run_server.py"
```

**Antigravity**: in the agent panel's MCP settings ("Manage MCP servers" → raw config), add the same block as for Claude Desktop to `mcp_config.json`:

```json
{
  "mcpServers": {
    "presfc-pack": { "command": "python", "args": ["<tool>\\run_server.py"] }
  }
}
```

**DeepSeek Harness (dsh)**: a ready patch file is in `integrations/dsh-presfc.patch.yml` (edit the path inside if needed).

```powershell
dsh web --patch "<tool>\integrations\dsh-presfc.patch.yml"
```

To keep it, copy its `- insert:` block into `~/.dsh/profiles/<profile>/cordis.patch.yml`. The tools then appear as `mcp__presfc__…`. dsh starts MCP servers with a cleaned environment, so pass settings such as `PRESFC_GAME_DIR` through an `env:` entry in the patch.

Any other MCP client works the same way: the server is a plain stdio MCP server started with `python <tool>\run_server.py`.

### Claude Code skill

```powershell
python "<tool>\presfc.py" install-skill
```

This writes `~/.claude/skills/presfc-pack/SKILL.md` with the path of this tool filled in (use `--dest` for a project's `.claude/skills/presfc-pack`). Claude then uses the command line below.

Codex reads the same skill format: `python "<tool>\presfc.py" install-skill --dest "%USERPROFILE%\.codex\skills\presfc-pack"`. Agents without skills (for example Antigravity) can use the command line directly: tell them to run `python "<tool>\presfc.py" tools` and follow the tool descriptions.

### Command line

```powershell
python "<tool>\presfc.py" tools                     # list tools
python "<tool>\presfc.py" run script.json           # run steps in one session
python "<tool>\presfc.py" call db_search_clubs '{"query": "Suzhou"}'
```

A script is a JSON list of steps; it stops at the first error (exit code 1):

```json
[
  {"tool": "pack_open", "arguments": {"path": "<edits folder>\\My pack"}},
  {"tool": "pack_set_club", "arguments": {"key": "cn|China First Division|Suzhou Rangers", "changes": {"rating": 55}}},
  {"tool": "pack_diff", "arguments": {}},
  {"tool": "pack_validate", "arguments": {}},
  {"tool": "pack_save", "arguments": {}}
]
```

Each command is a new session, so put a whole edit sequence in one script. Run it once without `pack_save` to preview.

### Local HTTP API

```powershell
python "<tool>\presfc.py" serve-http --port 8765 --token choose-a-secret
```

- `GET /tools?format=openai` (or `anthropic`, `mcp`): tool definitions to hand to the LLM.
- `POST /call` with `{"tool": "...", "arguments": {...}}` and header `Authorization: Bearer <token>` returns `{"ok": true, "result": ...}` or `{"ok": false, "error": "..."}`.
- Listens on 127.0.0.1 only and refuses requests from web pages. All calls share one session.

To get tool definitions without the server: `python "<tool>\presfc.py" tools --format openai`.

### Settings

- `PRESFC_GAME_DIR`: the game folder (the one containing `President_Data`), if it is not found automatically.
- `PRESFC_EDITS_DIR`: a different edits folder, for example a test copy.

## Example prompts

- "Create a pack called *Southern revamp*. Rename National Division South to Southern League and give its five weakest clubs a rating boost of 5."
- "Show me Suzhou Rangers' squad, then add three academy midfielders aged 17–18 with potential 70–78."
- "Diff the pack, then save it if I say yes."

Then open the pack in the game: **Editor & packs → your pack**, and read its readiness report.

## Tests

```powershell
python tests\test_prototype.py
```

The tests use a temporary folder and require Pillow and the installed Steam game. Build the Windows package with Pillow and PyInstaller installed using python -m PyInstaller --clean --noconfirm PresidentFC-PackTool.spec.
