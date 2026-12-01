"""Command line: the same tools as the MCP server, for scripts, humans and any agent with a shell.

  python -m presfc_pack tools [--format text|mcp|anthropic|openai]
  python -m presfc_pack call TOOL ['{"json": "args"}'] [--pack PATH] [--save]
  python -m presfc_pack run SCRIPT.json|-              # a list of {"tool": ..., "arguments": {...}}
  python -m presfc_pack serve-mcp                      # MCP over stdio
  python -m presfc_pack serve-http [--port 8765] [--token SECRET]
  python -m presfc_pack install-skill [--dest DIR]          # Claude Code skill

Each process has its own session, so a sequence of edits should go in one `run` script.
Output is JSON on stdout; the exit code is 1 if a step failed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .tools import EXPECTED_ERRORS, TOOLS, call_tool, specs

FROZEN = bool(getattr(sys, "frozen", False))
HERE = os.path.dirname(os.path.abspath(__file__))


def tool_home() -> str:
    """Folder of the exe (packaged) or of presfc.py (source)."""
    return os.path.dirname(sys.executable) if FROZEN else os.path.dirname(HERE)


def launch_parts() -> list[str]:
    """Command that starts this tool."""
    if FROZEN:
        return [sys.executable]
    return ["python", os.path.join(tool_home(), "presfc.py")]


def mcp_parts() -> list[str]:
    return launch_parts() + ["serve-mcp"]


def _q(part: str) -> str:
    return f'"{part}"' if " " in part else part


def setup_text() -> str:
    run = " ".join(_q(x) for x in launch_parts())
    mcp = mcp_parts()
    cmd, args = mcp[0], mcp[1:]
    js = json.dumps({"mcpServers": {"presfc-pack": {"command": cmd, "args": args}}}, ensure_ascii=False, indent=2)
    yaml_args = "[" + ", ".join("'" + a.replace("\\", "/") + "'" for a in args) + "]"
    return f"""President FC Pack Tool {__version__} (unofficial)
Build President FC database edit packs with an AI agent. Pick the way your agent connects:

1) Claude Code
   claude mcp add presfc-pack -- {" ".join(_q(x) for x in mcp)}

2) Codex
   codex mcp add presfc-pack -- {" ".join(_q(x) for x in mcp)}

3) Claude Desktop (claude_desktop_config.json) and Antigravity (MCP settings, mcp_config.json)
{js}

4) DeepSeek Harness (dsh): add to ~/.dsh/profiles/<profile>/cordis.patch.yml
- insert:
    - id: mcp-presfc
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: presfc
        transport: stdio
        command: '{cmd.replace(chr(92), "/")}'
        args: {yaml_args}

5) Skill (Claude Code or Codex) - writes SKILL.md with this tool's path:
   {run} install-skill
   {run} install-skill --dest "%USERPROFILE%\\.codex\\skills\\presfc-pack"

6) Any agent that can run commands, or scripts:
   {run} tools
   {run} run script.json

7) Other LLM apps over HTTP (OpenAI-style function calling):
   {run} serve-http --token choose-a-secret
   tool definitions: {run} tools --format openai

After the agent saves a pack, open it in the game: Editor & packs, then read the usability report.
"""


def _print(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _load_args(text: str | None) -> dict:
    if not text:
        return {}
    try:
        val = json.loads(text)
    except ValueError as e:
        raise SystemExit(f"arguments are not valid JSON: {e}")
    if not isinstance(val, dict):
        raise SystemExit("arguments must be a JSON object")
    return val


def run_steps(steps: list) -> tuple[list, bool]:
    results = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict) or "tool" not in step:
            results.append({"step": i, "ok": False, "error": 'each step must be {"tool": ..., "arguments": {...}}'})
            return results, False
        try:
            out = call_tool(step["tool"], step.get("arguments") or {})
            results.append({"step": i, "tool": step["tool"], "ok": True, "result": out})
        except EXPECTED_ERRORS as e:
            results.append({"step": i, "tool": step["tool"], "ok": False, "error": str(e)})
            return results, False
    return results, True


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
    if argv is None:
        argv = sys.argv[1:]
    if not argv:                                   # double-clicked: show how to connect an agent
        sys.stdout.write(setup_text())
        if FROZEN and sys.stdin and sys.stdin.isatty():
            input("\nPress Enter to close.")
        return 0
    ap = argparse.ArgumentParser(prog="PresidentFC-PackTool" if FROZEN else "presfc_pack",
                                 description="Build President FC edit packs.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="print ready-to-paste configs for Claude, Codex, Antigravity, dsh and others")
    t = sub.add_parser("tools", help="list tools or export their schemas")
    t.add_argument("--format", default="text", choices=["text", "mcp", "anthropic", "openai"])
    c = sub.add_parser("call", help="run one tool")
    c.add_argument("tool")
    c.add_argument("arguments", nargs="?", help="JSON object")
    c.add_argument("--pack", help="open this pack first")
    c.add_argument("--save", action="store_true", help="save the pack afterwards")
    r = sub.add_parser("run", help="run a JSON list of tool calls in one session")
    r.add_argument("script", help="file path, or - for stdin")
    sub.add_parser("serve-mcp", help="MCP server over stdio")
    h = sub.add_parser("serve-http", help="local HTTP API")
    h.add_argument("--port", type=int, default=8765)
    h.add_argument("--token", help="require this bearer token")
    k = sub.add_parser("install-skill", help="write a Claude Code skill that uses this CLI")
    k.add_argument("--dest", default=os.path.join(os.path.expanduser("~"), ".claude", "skills", "presfc-pack"),
                   help="skill folder (default: ~/.claude/skills/presfc-pack)")
    a = ap.parse_args(argv)

    if a.cmd == "setup":
        sys.stdout.write(setup_text())
        return 0
    if a.cmd == "install-skill":
        run = " ".join(_q(x.replace("\\", "/")) for x in launch_parts())
        launcher = run
        text = open(os.path.join(HERE, "skill_template.md"), encoding="utf-8").read().replace("{RUN}", run)
        os.makedirs(a.dest, exist_ok=True)
        target = os.path.join(a.dest, "SKILL.md")
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        _print({"installed": target, "launcher": launcher})
        return 0

    if a.cmd == "tools":
        if a.format == "text":
            for name, spec in TOOLS.items():
                sys.stdout.write(f"{name}\n    {spec['spec']['description']}\n")
        else:
            _print(specs(a.format))
        return 0
    if a.cmd == "serve-mcp":
        from .mcp_server import main as mcp_main
        mcp_main()
        return 0
    if a.cmd == "serve-http":
        from .http_server import serve
        serve(a.port, a.token)
        return 0
    if a.cmd == "call":
        steps = []
        if a.pack:
            steps.append({"tool": "pack_open", "arguments": {"path": a.pack}})
        steps.append({"tool": a.tool, "arguments": _load_args(a.arguments)})
        if a.save:
            steps.append({"tool": "pack_save", "arguments": {}})
        results, ok = run_steps(steps)
        _print(results[-1] if ok else results)
        return 0 if ok else 1
    if a.cmd == "run":
        text = sys.stdin.read() if a.script == "-" else open(a.script, encoding="utf-8").read()
        try:
            steps = json.loads(text)
        except ValueError as e:
            raise SystemExit(f"script is not valid JSON: {e}")
        if not isinstance(steps, list):
            raise SystemExit('script must be a JSON list of {"tool": ..., "arguments": {...}}')
        results, ok = run_steps(steps)
        _print({"ok": ok, "steps": results})
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
