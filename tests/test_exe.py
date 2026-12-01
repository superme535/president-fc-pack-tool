"""Checks the packaged exe. Usage: python tests/test_exe.py PATH\\TO\\PresidentFC-PackTool.exe

Uses a temporary edits folder; never writes to the game's real packs.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

EXE = os.path.abspath(sys.argv[1])
TMP = tempfile.mkdtemp(prefix="presfc-exe-test-")
ENV = {**os.environ, "PRESFC_EDITS_DIR": os.path.join(TMP, "edits")}
os.makedirs(ENV["PRESFC_EDITS_DIR"])
ok = []


def check(name, cond, detail=""):
    ok.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def run(*args, stdin=None):
    r = subprocess.run([EXE, *args], input=stdin, capture_output=True, text=True, encoding="utf-8", env=ENV,
                       timeout=180)
    return r.returncode, r.stdout, r.stderr


code, out, _ = run("--version")
check("version", code == 0 and out.strip() == "0.1.0", out)
code, out, _ = run("setup")
check("setup shows exe path and serve-mcp", code == 0 and EXE in out and "serve-mcp" in out and "python" not in out.split(
    "6)")[0], out[:300])
code, out, _ = run("tools", "--format", "openai")
n_tools = len(json.loads(out))
check("tools export", code == 0 and n_tools >= 25, n_tools)

img = os.path.join(TMP, "badge.png")
from PIL import Image  # noqa: E402
Image.new("RGB", (100, 140), (20, 120, 60)).save(img)
script = [
    {"tool": "pack_create", "arguments": {"name": "Exe test"}},
    {"tool": "pack_batch", "arguments": {"ops": [
        {"op": "set_club", "key": "cn|China First Division|Suzhou Rangers", "changes": {"name": "Exe FC", "rating": 50}},
        {"op": "add_player", "club_key": "cn|China First Division|Suzhou Rangers", "player": {
            "fn": "Li", "ln": "Ming", "nat": "cn", "pos": "Mc", "b": "2008-01-01", "abi": 50, "pot": 70, "h": 178,
            "w": 70, "sk": 1}},
        {"op": "set_club_badge", "key": "cn|China First Division|Suzhou Rangers", "image_path": img}]}},
    {"tool": "pack_validate", "arguments": {}},
    {"tool": "pack_save", "arguments": {}},
]
code, out, err = run("run", "-", stdin=json.dumps(script))
res = json.loads(out) if out.strip().startswith("{") else {}
check("run script incl. image (Pillow bundled)", code == 0 and res.get("ok"), err[-500:] or out[:500])
if res.get("ok"):
    path = res["steps"][0]["result"]["path"]
    data = json.load(open(os.path.join(path, "edit.json"), encoding="utf-8"))
    badge = os.path.join(path, data["badges"]["cn|China First Division|Suzhou Rangers"])
    check("badge written as 512x512 PNG", Image.open(badge).size == (512, 512))

# MCP over stdio
p = subprocess.Popen([EXE, "serve-mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                     text=True, encoding="utf-8", env=ENV)
p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}) + "\n")
p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "db_search_clubs", "arguments": {"query": "Suzhou", "nation": "cn"}}}) + "\n")
p.stdin.flush()
r1, r2 = json.loads(p.stdout.readline()), json.loads(p.stdout.readline())
p.stdin.close(); p.wait(30)
check("mcp initialize", r1["result"]["serverInfo"]["name"] == "presfc-pack")
check("mcp tool call", "Suzhou Rangers" in r2["result"]["content"][0]["text"])

# HTTP
h = subprocess.Popen([EXE, "serve-http", "--port", "8799", "--token", "x"], stderr=subprocess.PIPE, env=ENV)
body = None
for _ in range(60):
    try:
        req = urllib.request.Request("http://127.0.0.1:8799/health", headers={"Authorization": "Bearer x"})
        body = json.loads(urllib.request.urlopen(req, timeout=2).read())
        break
    except OSError:
        time.sleep(0.5)
check("http health", body and body.get("ok"), body)
h.terminate(); h.wait(10)

# skill
dest = os.path.join(TMP, "skill")
code, out, _ = run("install-skill", "--dest", dest)
skill = open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read() if code == 0 else ""
check("skill uses the exe", EXE.replace("\\", "/") in skill and "python" not in skill.split("```")[1], skill[:400])

shutil.rmtree(TMP, ignore_errors=True)
print(f"TOTAL {sum(ok)}/{len(ok)}")
sys.exit(0 if all(ok) else 1)
