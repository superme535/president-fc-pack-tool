"""Prototype tests. Uses a temporary edits folder; never writes to the game's real packs.

Run:  python tests/test_prototype.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
REAL_EDITS = os.path.join(os.path.expanduser("~"), "AppData", "LocalLow", "Komochigame", "President", "edits")

TMP = tempfile.mkdtemp(prefix="presfc-pack-test-")
os.environ["PRESFC_EDITS_DIR"] = os.path.join(TMP, "edits")
os.makedirs(os.environ["PRESFC_EDITS_DIR"])

from presfc_pack.db import Database  # noqa: E402
from presfc_pack.pack import Pack, create_pack, list_packs  # noqa: E402
from presfc_pack.rules import RuleError  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def raises(fn, *a):
    try:
        fn(*a)
    except RuleError as e:
        return str(e)
    return None


db = Database()
check("database loads", len(db.players) > 60000 and len(db.clubs) > 2000, f"{db.version}")

# --- existing game-made pack round trip -------------------------------------
src = os.path.join(REAL_EDITS, "1")   # a pack saved by the game's Editor, if this machine has one
real_before = {}
if os.path.isdir(src):
    real_before = {f: open(os.path.join(src, f), "rb").read() for f in os.listdir(src) if f.startswith("edit.json")}
    shutil.copytree(src, os.path.join(os.environ["PRESFC_EDITS_DIR"], "1"))
    p = Pack(db, os.path.join(os.environ["PRESFC_EDITS_DIR"], "1"))
    v = p.validate()
    check("game-made pack validates with no errors", v["ok"], v["errors"])
    check("game-made pack is writable copy", p.write_block() is None, p.write_block())
    before = json.dumps(p.data, sort_keys=True)
    p.save()
    after = json.load(open(p.file, encoding="utf-8"))
    after["meta"]["modified"] = p._saved["meta"]["modified"]
    check("save without edits keeps content", json.dumps(after, sort_keys=True) == before)
    check("backup rotated", os.path.exists(p.file + ".bak1"))
else:
    print("SKIP game-made pack round trip (no edits\1 pack on this machine)")

# --- create + edits ----------------------------------------------------------
path = create_pack(db, "Proto test", "made by tests")
p = Pack(db, path)
check("new pack has meta", p.meta.get("dbVersion") == db.version and p.meta.get("id") and p.meta.get("gameVersion"),
      p.meta)
ck = "cn|China First Division|Suzhou Rangers"
r = p.set_club(ck, {"name": "Proto FC", "rating": 50, "home": {"p": "#112233", "s": "#ffffff"}})
check("club set", p.data["clubs"][ck] == {"name": "Proto FC", "rating": 50, "home": {"p": "#112233", "s": "#FFFFFF"}},
      p.data["clubs"].get(ck))
p.set_club(ck, {"rating": db.clubs[ck]["rating"]})
check("setting official value drops field", "rating" not in p.data["clubs"][ck])
check("club rating limit 33-95", raises(p.set_club, ck, {"rating": 32}) and raises(p.set_club, ck, {"rating": 96}))
check("unknown club field refused", raises(p.set_club, ck, {"stadium": "X"}))
check("unknown club refused", raises(p.set_club, "cn|Nope|Nope", {"name": "X"}))
bj = "cn|China Premier Division|Beijing Spartans"
r = p.set_club(bj, {"rival": "Shanghai Red"})
check("rival set (verified)", p.data["clubs"][bj] == {"rival": "Shanghai Red"} and not r["warnings"])
check("rival must exist in the same nation", raises(p.set_club, bj, {"rival": "Madrid Blancos"}))
check("rival cannot be itself", raises(p.set_club, bj, {"rival": "Beijing Spartans"}))
check("parent club (locked in game) refused", raises(p.set_club, bj, {"parent": "Shanghai Red"}))
p.remove("clubs", bj)

lk = "eng|6|National Division South"
p.set_league(lk, {"name": "Southern League", "rating": 45, "tieBreak": "h2h"})
check("league set", p.data["leagues"][lk]["rating"] == 45)
check("league rating limit 35-99", raises(p.set_league, lk, {"rating": 34}) and raises(p.set_league, lk, {"rating": 100}))
check("bad tieBreak refused", raises(p.set_league, lk, {"tieBreak": "goals"}))

pk = "cn|China Premier Division|Shanghai Red|44279"
p.set_player(pk, {"abi": 80, "pot": 90, "fn": "Proto"})
check("player set", p.data["players"][pk] == {"abi": 80, "pot": 90, "fn": "Proto"}, p.data["players"].get(pk))
check("pot below abi refused", raises(p.set_player, pk, {"pot": 70}))
check("player limit 1-99", raises(p.set_player, pk, {"abi": 0}) and raises(p.set_player, pk, {"pot": 100}))
check("bad position refused", raises(p.set_player, pk, {"pos": "ST"}))
check("unknown nation refused", raises(p.set_player, pk, {"nat": "xx"}))
check("age out of range refused", raises(p.set_player, pk, {"b": "2015-01-01"}))
r = p.set_player(pk, {"pos2": ["Dc"]})
check("pos2 verified (no warning)", not r["warnings"] and p.data["players"][pk]["pos2"] == ["Dc"])
p.set_player(pk, {"pos2": []})
check("pos2 can be cleared with []", p.data["players"][pk]["pos2"] == [])
r = p.set_player(pk, {"wg": 30000})
check("wg is verified (no warning)", not r["warnings"])

new = {"fn": "Li", "ln": "Ming", "nat": "cn", "pos": "Mc", "b": "2006-03-01", "abi": 55, "pot": 72,
       "h": 178, "w": 70, "sk": 1}
a1 = p.add_player(ck, new)
a2 = p.add_player(ck, {**new, "fn": "Wang"})
check("added ids start at 900000 and increase", (a1["entry"]["id"], a2["entry"]["id"]) == (900000, 900001))
check("missing fields refused", raises(p.add_player, ck, {"fn": "X"}))
p.set_player(a1["player_key"], {"abi": 60})
check("edit added player", p.data["playerAdds"][ck][0]["abi"] == 60)
p.remove("playerAdds", a2["player_key"])
check("remove added player", len(p.data["playerAdds"][ck]) == 1)
p.remove("players", pk, "wg")
p.remove("players", pk, "pos2")
check("remove one field", "wg" not in p.data["players"][pk])

d = p.diff()
check("diff lists changes", any(r["field"] == "abi" and r["official"] == 70 and r["new"] == 80 for r in d)
      and any(r["field"] == "pot" and "set by the game" in str(r["official"]) for r in d))
v = p.validate()
check("validate ok", v["ok"], v["errors"])
s = p.save()
reloaded = Pack(db, path)
check("saved pack reloads identical", reloaded.data == p.data)

# --- nations, competitions, removing and moving players ---------------------
q = Pack(db, create_pack(db, "Proto test 2"))
off_home = db.nations["cn"]["kit"]["home"]
r = q.set_nation("cn", {"home": {"pat": 1, "p": off_home["p"], "s": "#FFDE00"}, "tax": 2})
check("nation kit stores only differences", q.data["nations"]["cn"]["home"] == {"pat": 1}, q.data["nations"]["cn"])
check("nation tax accepted (verified)", q.data["nations"]["cn"].get("tax") == 2 and not r["warnings"])
check("unknown nation refused", raises(q.set_nation, "zz", {"tax": 1}))
q.add_city("cn", "zhangjiajie", 109.09, 28.64)
check("city added", q.data["nations"]["cn"]["addCities"] == ["zhangjiajie"]
      and q.data["nations"]["cn"]["cityGeo"]["zhangjiajie"] == [109.09, 28.64])
check("duplicate city refused", raises(q.add_city, "cn", "Shanghai", 121.4, 31.2))
check("bad coordinates refused", raises(q.add_city, "cn", "Nowhere", 200, 10))
q.remove("nations", "cn", "city:zhangjiajie")
check("city removed", "addCities" not in q.data["nations"]["cn"])
r = q.set_comp_name("euro|ucl", "Champions 1")
check("comp renamed", q.data["comps"]["euro|ucl"] == "Champions 1" and not r["warnings"])
check("unverified comp warns", q.set_comp_name("world|cwc", "World Club Cup")["warnings"])
check("unknown comp refused", raises(q.set_comp_name, "euro|xyz", "X"))
r = q.set_comp_name("nat|cn|main", "中国 1 Cup")
check("domestic main cup rename (verified)", q.data["comps"]["nat|cn|main"] == "中国 1 Cup" and not r["warnings"])
check("domestic cup of unknown nation refused", raises(q.set_comp_name, "nat|zz|main", "X"))

victim = "cn|China First Division|Suzhou Rangers|45080"
q.remove_player(victim)
check("remove official player", q.data["players"][victim] == {"remove": True})
check("edit of removed player refused", raises(q.set_player, victim, {"abi": 60}))
q.remove("players", victim)
check("undo removal", victim not in q.data.get("players", {}))

mover = "cn|China First Division|Suzhou Rangers|45079"
q.set_player(mover, {"abi": 57, "pot": 57, "cy": 5})
r = q.move_player(mover, "cn|China Premier Division|Shanghai Red")
moved = q.data["playerAdds"]["cn|China Premier Division|Shanghai Red"][0]
check("move = remove + re-add with same id", q.data["players"][mover] == {"remove": True} and moved["id"] == 45079
      and moved["abi"] == 57 and moved["cy"] == 5 and moved["tr"] == db.players[mover]["tr"], moved)
check("moved player key returned", r["player_key"] == "cn|China Premier Division|Shanghai Red|45079")
q.set_player(r["player_key"], {"abi": 56})
check("edit moved player at new club", moved["abi"] == 56)
v = q.validate()
check("pack with move validates", v["ok"], v["errors"])
check("diff shows the move", any(x["field"] == "moved" for x in q.diff()))
q.remove("players", mover)
check("undo move removes the copy", "playerAdds" not in q.data and mover not in q.data.get("players", {}))
na = q.add_player("cn|China First Division|Suzhou Rangers", new)
r = q.move_player(na["player_key"], "cn|China Premier Division|Shanghai Red")
check("move an added player", r["player_key"].endswith("|900000")
      and "cn|China First Division|Suzhou Rangers" not in q.data["playerAdds"])
bad = Pack(db, create_pack(db, "Proto test 3"))
bad.data["playerAdds"] = {"cn|China Premier Division|Shanghai Red": [{**db.players[mover]}]}
check("low id without removal is an error", not bad.validate()["ok"])

mk = "cn|China First Division|Dingnan City"
r = q.set_manager(mk, {"fn": "test", "ln": "1", "rating": 99, "formation": 0, "tr": ["AttackingMind", "LeagueGrinder"]})
check("manager set (verified fields, no warning)", q.data["managers"][mk]["rating"] == 99 and not r["warnings"])
check("unknown manager trait refused", raises(q.set_manager, mk, {"tr": ["Loyal"]}))
check("manager rating limit", raises(q.set_manager, mk, {"rating": 100}))
check("formation limit", raises(q.set_manager, mk, {"formation": 11}))
check("manager fields the game locks are refused", raises(q.set_manager, mk, {"nat": "eng"})
      and raises(q.set_manager, mk, {"b": "1970-01-01"}) and raises(q.set_manager, mk, {"pot": 80}))
no_mgr = next((k for k in db.clubs if k not in db.managers), None)
if no_mgr:
    check("club without manager refused", raises(q.set_manager, no_mgr, {"rating": 50}))
a_, b_ = "cn|China First Division|Dalian Kun", "cn|China Premier Division|Shanghai Blue"
q.swap_clubs(a_, b_)
check("swap stored as a pair", q.data["swaps"] == [[a_, b_]])
check("club already swapped refused", raises(q.swap_clubs, a_, "cn|China Premier Division|Shanghai Red"))
check("same-league swap refused", raises(q.swap_clubs, "cn|China Premier Division|Shanghai Red",
                                         "cn|China Premier Division|Shanghai Blue"))
check("diff shows swap", any(x["section"] == "swaps" for x in q.diff()))
q.set_league("cn|1|China Premier Division", {"relegation": 4})
v = q.validate()
check("promotion/relegation mismatch warns", any("now relegates 4" in w for w in v["warnings"]), v["warnings"])
q.set_league("cn|2|China First Division", {"promotion": 4})
v = q.validate()
check("matching promotion/relegation is clean", not any("relegates" in w for w in v["warnings"]) and v["ok"], v)
check("too many promoted refused at validate", (q.set_league("cn|2|China First Division", {"promotion": 10, "relegation": 10})
                                                 and not q.validate()["ok"]))
q.set_league("cn|2|China First Division", {"promotion": 4, "relegation": 0})
q.remove("swaps", b_)
check("swap removed", "swaps" not in q.data)

# images: use a test image made here (a JPEG with EXIF, 300x200)
from PIL import Image  # noqa: E402
src_img = os.path.join(TMP, "badge.jpg")
im = Image.new("RGB", (300, 200), (200, 30, 30))
exif = Image.Exif()
exif[0x010F] = "TestCamera"
im.save(src_img, "JPEG", exif=exif)
r = q.set_image("badges", ck, src_img)
rel = q.data["badges"][ck]
check("badge referenced", rel.startswith("badges/") and rel.endswith(".png"))
check("image not written before save", not os.path.exists(os.path.join(q.path, rel)))
r = q.set_image("portraits", "cn|China Premier Division|Shanghai Red|44279", src_img)
check("portrait keyed by player id", "44279" in q.data["portraits"])
check("portrait for unknown player refused", raises(q.set_image, "portraits", "123456789", src_img))
check("missing image file refused", raises(q.set_image, "badges", ck, os.path.join(TMP, "nope.png")))
check("non-image refused", raises(q.set_image, "badges", ck, os.path.abspath(__file__)))
with open(q.file, "rb") as f:
    previous_json = f.read()
replace = os.replace


def fail_json_replace(src, dst):
    if dst == q.file:
        raise PermissionError("simulated edit.json replacement failure")
    return replace(src, dst)


with patch("presfc_pack.pack.os.replace", side_effect=fail_json_replace):
    try:
        q.save()
    except PermissionError:
        failed = True
    else:
        failed = False
check("failed JSON replacement removes new images", failed and not os.path.exists(os.path.join(q.path, rel)))
with open(q.file, "rb") as f:
    check("failed JSON replacement preserves edit.json", f.read() == previous_json)
q.save()
out = Image.open(os.path.join(q.path, rel))
check("saved badge is 512x512 RGBA PNG", out.format == "PNG" and out.size == (512, 512) and out.mode == "RGBA")
check("metadata stripped", not out.getexif() and "exif" not in out.info)
q.remove("portraits", "44279")
check("portrait reference removed", "portraits" not in q.data)
v = q.validate()
check("orphan image file warned", any("unused file portraits/" in w for w in v["warnings"]), v["warnings"])
q.save()

# tamper detection
open(p.file, "a", encoding="utf-8").write(" ")
p.set_player(pk, {"abi": 81})
check("refuses to overwrite a file changed on disk", raises(p.save))

# workshop packs are read-only
ws = [x for x in list_packs() if x["origin"] == "workshop"]
if ws:
    w = Pack(db, ws[0]["path"])
    check("workshop pack read-only", raises(w.set_club, ck, {"name": "X"}))

# --- MCP server over stdio ----------------------------------------------------
proc = subprocess.Popen([sys.executable, "-m", "presfc_pack.mcp_server"], cwd=ROOT, stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                        env={**os.environ})


def rpc(i, method, params=None):
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}) + "\n")
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


init = rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}})
proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
check("mcp initialize", init["result"]["serverInfo"]["name"] == "presfc-pack")
tools = rpc(2, "tools/list")["result"]["tools"]
check("mcp lists tools", len(tools) >= 15, [t["name"] for t in tools])


def call(i, name, args):
    r = rpc(i, "tools/call", {"name": name, "arguments": args})["result"]
    return r.get("isError", False), r["content"][0]["text"]


err, txt = call(3, "db_search_clubs", {"query": "Suzhou", "nation": "cn"})
check("mcp db_search_clubs", not err and "Suzhou Rangers" in txt)
err, txt = call(4, "pack_create", {"name": "MCP test"})
check("mcp pack_create", not err)
err, txt = call(5, "pack_batch", {"ops": [
    {"op": "set_club", "key": ck, "changes": {"name": "Batch FC"}},
    {"op": "add_player", "club_key": ck, "player": new},
    {"op": "set_player", "key": pk, "changes": {"abi": 120}},
]})
check("mcp batch rolls back on error", err and "rolled back" in txt)
err, txt = call(6, "pack_show", {})
check("mcp nothing applied after rollback", not err and json.loads(txt)["counts"]["clubs"] == 0)
err, txt = call(7, "pack_batch", {"ops": [
    {"op": "set_club", "key": ck, "changes": {"name": "Batch FC"}},
    {"op": "add_player", "club_key": ck, "player": new}]})
check("mcp batch applies", not err and json.loads(txt)["applied"] == 2)
err, txt = call(8, "pack_save", {})
check("mcp save", not err)
proc.stdin.close()
proc.wait(10)

# --- CLI -------------------------------------------------------------------------
def cli(*args, stdin=None):
    r = subprocess.run([sys.executable, "-m", "presfc_pack", *args], cwd=ROOT, input=stdin, capture_output=True,
                       text=True, encoding="utf-8", env={**os.environ})
    return r.returncode, r.stdout, r.stderr


code, out, err = cli("tools", "--format", "openai")
oa = json.loads(out)
check("cli exports openai tool schemas", code == 0 and oa[0]["type"] == "function" and len(oa) == len(tools), err)
code, out, _ = cli("tools", "--format", "anthropic")
check("cli exports anthropic tool schemas", code == 0 and "input_schema" in json.loads(out)[0])
script = json.dumps([
    {"tool": "pack_create", "arguments": {"name": "CLI test"}},
    {"tool": "pack_set_club", "arguments": {"key": ck, "changes": {"name": "Cli FC"}}},
    {"tool": "pack_validate", "arguments": {}},
    {"tool": "pack_save", "arguments": {}},
])
code, out, err = cli("run", "-", stdin=script)
res = json.loads(out)
check("cli run script", code == 0 and res["ok"] and len(res["steps"]) == 4, err or out[:300])
cli_pack = res["steps"][0]["result"]["path"]
code, out, _ = cli("call", "pack_set_club", json.dumps({"key": ck, "changes": {"rating": 20}}), "--pack", cli_pack)
check("cli call reports errors with exit code 1", code == 1 and "rating" in out)
code, out, _ = cli("call", "pack_set_club", json.dumps({"key": ck, "changes": {"rating": 60}}), "--pack", cli_pack,
                   "--save")
check("cli call --pack --save", code == 0 and json.load(open(os.path.join(cli_pack, "edit.json"), encoding="utf-8"))
      ["clubs"][ck]["rating"] == 60)

# --- HTTP API ----------------------------------------------------------------------
import threading  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

from presfc_pack.http_server import make_server  # noqa: E402

srv = make_server(0, token="t0ken")
port = srv.server_port
threading.Thread(target=srv.serve_forever, daemon=True).start()


def http(method, path, body=None, headers=None):
    h = {"Authorization": "Bearer t0ken", "Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


st, body = http("GET", "/tools?format=openai")
check("http lists tools", st == 200 and body["ok"] and len(body["tools"]) == len(tools))
st, body = http("POST", "/call", {"tool": "db_search_clubs", "arguments": {"query": "Suzhou", "nation": "cn"}})
check("http call", st == 200 and body["ok"] and body["result"][0]["name"] == "Suzhou Rangers")
st, body = http("POST", "/call", {"tool": "pack_open", "arguments": {"path": cli_pack}})
st, body = http("POST", "/call", {"tool": "pack_set_club", "arguments": {"key": ck, "changes": {"rating": 99}}})
check("http returns tool errors", st == 200 and not body["ok"] and "rating" in body["error"])
st, body = http("POST", "/call", {"tool": "pack_show", "arguments": {}})
check("http keeps one session", st == 200 and body["ok"] and body["result"]["path"] == cli_pack)
st, _ = http("GET", "/tools", headers={"Authorization": "Bearer wrong"})
check("http token required", st == 401)
st, _ = http("POST", "/call", {"tool": "pack_list"}, headers={"Origin": "https://evil.example"})
check("http refuses web-page origins", st == 403)
st, _ = http("POST", "/call", {"tool": "pack_list"}, headers={"Content-Type": "text/plain"})
check("http requires JSON content type", st == 415)
srv.shutdown()

real_after = ({f: open(os.path.join(src, f), "rb").read() for f in os.listdir(src) if f.startswith("edit.json")}
              if os.path.isdir(src) else {})
check("real game pack untouched", real_before == real_after)
shutil.rmtree(TMP, ignore_errors=True)
print(f"TOTAL {sum(results)}/{len(results)}")
sys.exit(0 if all(results) else 1)
