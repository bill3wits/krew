#!/usr/bin/env python3
"""A FAKE `hermes` for the one-off team tests: records every call in $FAKE_KANBAN_STATE (json) and plays back canned
answers. Understands only: kanban [--board B] boards create|rm, create, list, show, block, reclaim, unblock,
dispatch. Nothing real is touched; a test edits the state file to play a worker finishing a card."""
import json, os, re, sys

P = os.environ["FAKE_KANBAN_STATE"]
try:
    S = json.load(open(P))
except OSError:
    S = {"boards": {}, "calls": [], "n": 0}
a = sys.argv[1:]
S["calls"].append(a)


def save():
    json.dump(S, open(P, "w"))


assert a and a[0] == "kanban", a
a = a[1:]
board = None
if a and a[0] == "--board":
    board, a = a[1], a[2:]
cmd = a[0]
if cmd == "boards":
    sub, slug = a[1], a[2]
    if sub == "create":
        S["boards"][slug] = {"tasks": {}, "archived": False}
        print(f"Created board {slug}")
    elif sub == "rm":
        if slug not in S["boards"]:
            save(); print("board not found"); sys.exit(1)
        S["boards"][slug]["archived"] = True
        print(f"Archived {slug}")
    save(); sys.exit(0)
B = S["boards"].get(board)
if B is None:
    save(); print("unknown board"); sys.exit(1)
T = B["tasks"]
if cmd == "create":
    S["n"] += 1
    tid = "t_%08x" % (0xabc000 + S["n"])
    parents = [a[i + 1] for i, x in enumerate(a) if x == "--parent"]
    ready = all(T[p]["status"] == "done" for p in parents)
    assignee = a[a.index("--assignee") + 1]
    T[tid] = {"id": tid, "title": a[1], "status": "ready" if ready else "todo", "parents": parents,
              "assignee": assignee, "args": a}
    print(json.dumps({"id": tid}))
elif cmd == "list":
    print(json.dumps([{k: v for k, v in t.items() if k != "args"} for t in T.values()]))
elif cmd == "show":
    print(json.dumps({"task": T[a[1]]}))
elif cmd in ("block", "reclaim", "unblock"):
    t = T[a[1]]
    if cmd == "block":
        t["status"], t["block_reason"] = "blocked", " ".join(x for x in a[2:] if not x.startswith("--") and x != "transient")
    elif cmd == "reclaim":
        t["status"] = "ready"
    else:
        t["status"] = "ready"
    print("ok")
elif cmd == "dispatch":
    mx = int(a[a.index("--max") + 1])
    n = 0
    for t in T.values():
        if t["status"] == "todo" and all(T[p]["status"] == "done" for p in t["parents"]):
            t["status"] = "ready"
        if t["status"] == "ready" and n < mx:
            t["status"] = "running"; n += 1
    print(json.dumps({"spawned": n}))
else:
    print("unsupported in the fake:", cmd); save(); sys.exit(2)
save()
