"""MCP server (stdio, JSON-RPC 2.0) that lets an LLM build President FC edit packs.

Run:  python -m presfc_pack serve-mcp      (or python run_server.py)
No third-party packages are needed.
"""
from __future__ import annotations

import json
import sys
import traceback

from . import __version__
from .tools import EXPECTED_ERRORS, INSTRUCTIONS, TOOLS, call_tool, specs

PROTOCOL = "2025-06-18"


# ---------------- JSON-RPC loop ----------------
def _reply(id_, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(msg: dict):
    method, id_ = msg.get("method"), msg.get("id")
    if id_ is None:                      # notification
        return
    if method == "initialize":
        ver = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
        _reply(id_, {"protocolVersion": ver, "capabilities": {"tools": {}},
                     "serverInfo": {"name": "presfc-pack", "version": __version__},
                     "instructions": INSTRUCTIONS})
    elif method == "ping":
        _reply(id_, {})
    elif method == "tools/list":
        _reply(id_, {"tools": specs("mcp")})
    elif method == "tools/call":
        params = msg.get("params") or {}
        t = TOOLS.get(params.get("name"))
        if not t:
            _reply(id_, error={"code": -32602, "message": f"unknown tool {params.get('name')!r}"})
            return
        try:
            out = call_tool(params.get("name"), params.get("arguments") or {})
            _reply(id_, {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]})
        except EXPECTED_ERRORS as e:
            _reply(id_, {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc(file=sys.stderr)
            _reply(id_, {"content": [{"type": "text", "text": f"Internal error: {e}"}], "isError": True})
    else:
        _reply(id_, error={"code": -32601, "message": f"method not found: {method}"})


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            _reply(None, error={"code": -32700, "message": "parse error"})
            continue
        handle(msg)


if __name__ == "__main__":
    main()
