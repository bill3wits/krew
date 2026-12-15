"""krew-hermes-update.py candidate (k29 part L6): the maker's command tries the recorded patch series on a NEW Hermes commit.

Everything runs on tiny git repos in tmp_path. No test touches a network, ~/.krew or a real Hermes."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def load(name, fn):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / fn)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


KC = load("krew_hermes_candidate_t", "krew_hermes_candidate.py")
KU = load("krew_hermes_update_c", "krew-hermes-update.py")


def g(d: Path, *a: str, inp=None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@localhost", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@localhost", "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True, env=env, input=inp).stdout.strip()


def put(d: Path, rel: str, text: str):
    f = d / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def commit(d: Path, msg: str) -> str:
    g(d, "add", "-A")
    g(d, "commit", "-q", "-m", msg)
    return g(d, "rev-parse", "HEAD")


A5 = "one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n"


def make_world(tmp_path: Path, *, old_is_live: bool = False):
    """BASE, seven patches cut on it, and a NEW upstream commit that treats each one differently."""
    up = tmp_path / "up"
    up.mkdir()
    g(up, "init", "-q", "-b", "main")
    put(up, "hermes_cli/a.py", A5)
    put(up, "hermes_cli/b.py", A5)
    put(up, "hermes_cli/c.py", A5)
    put(up, "hermes_cli/d.py", A5)
    put(up, "hermes_cli/e.py", "import os\nx = 1\n")
    put(up, "cron/x.py", A5)
    put(up, "toolsets_old.py", "TOOLSETS = {}\n")
    launcher = "#!/bin/sh\necho launcher one\necho launcher two\necho launcher three\n"
    put(up, "tools/old/launcher.sh", launcher)
    put(up, "tools/old/runtime.py", "LAUNCHER = 'launcher.sh'\n")
    base = commit(up, "base")
    patches = tmp_path / "patches"
    patches.mkdir()

    def cut(name: str, header: str, edits: dict[str, tuple[str, str]], extra: str = ""):
        for rel, (old, new) in edits.items():
            put(up, rel, (up / rel).read_text().replace(old, new, 1))
        diff = g(up, "diff")
        g(up, "checkout", "-q", "--", ".")
        (patches / name).write_text(header + diff + "\n")

    cut("10-applies.patch", "# why: x\n", {"hermes_cli/b.py": ("two", "TWO")})
    cut("20-stale.patch", "# why: x\n", {"hermes_cli/a.py": ("two", "TWO")})
    cut("30-already.patch", "# why: x\n", {"hermes_cli/c.py": ("three", "THREE")})
    cut("40-super.patch", "# upstream: SUPER\n", {"cron/x.py": ("four", "FOUR")})
    cut("50-moved.patch", "# why: x\n", {"hermes_cli/d.py": ("five", "FIVE")})
    cut("60-dead.patch", "# why: x\n", {"tools/old/launcher.sh": ("two", "TWO")})
    cut("70-shim.patch", "# why: x\n", {"hermes_cli/e.py": ("import os\n", "import os\nimport toolsets_old\n")})
    # the upstream moves
    put(up, "hermes_cli/a.py", A5.replace("two", "deux"))
    commit(up, "reword two in a.py")
    put(up, "hermes_cli/c.py", A5.replace("three", "THREE"))
    commit(up, "c.py gets THREE")
    put(up, "cron/x.py", A5.replace("four", "quatre"))
    cron = commit(up, "cron: boot the worker its own way")
    g(up, "mv", "hermes_cli/d.py", "hermes_cli/d2.py")
    commit(up, "move d.py to d2.py")
    put(up, "toolsets_old.py", '"""Deprecated: this module has moved to tools.toolsets."""\nfrom tools.toolsets import *\n')
    put(up, "bots/new/launcher.sh", launcher)
    put(up, "bots/new/runtime.py", "LAUNCHER = 'launcher.sh'\n")
    put(up, "gateway/g.py", "import bots.new.runtime\n" + ("import tools.old.runtime\n" if old_is_live else ""))
    new = commit(up, "the launcher lives in bots/new")
    sup = (patches / "40-super.patch").read_text().replace("SUPER", f"superseded by {cron} (cron fix); drop it")
    (patches / "40-super.patch").write_text(sup)
    names = sorted(p.name for p in patches.glob("*.patch"))
    pin = {"repo": str(up), "commit": base, "describe": "v1", "version": "1.0", "patches": [
        {"file": n, "sha256": hashlib.sha256((patches / n).read_bytes()).hexdigest(), "tests": []} for n in names]}
    entry = {"id": "1.0", "version": "1.0", "commit": base, "repo": str(up), "pin_file": "config/pin-1.json"}
    lst = {"recommended": "1.0", "entries": [entry]}
    return {"up": up, "base": base, "new": new, "patches": patches, "pin": pin, "entry": entry, "lst": lst, "cron": cron}


def run(w, **kw):
    kw.setdefault("run_outcalls", False)
    kw.setdefault("do_tests", False)
    return KC.candidate(w["up"], lst=w["lst"], entry=w["entry"], pin=w["pin"], commit=w["new"], patches_dir=w["patches"], **kw)


def verdicts(rep):
    return {x["name"]: x["verdict"] for x in rep["patches"]}


def test_each_patch_gets_its_own_verdict(tmp_path):
    w = make_world(tmp_path)
    rep = run(w)
    assert rep["ok"], rep
    v = verdicts(rep)
    assert v["10-applies.patch"] == "APPLIES"
    assert v["20-stale.patch"] == "STALE"
    assert v["30-already.patch"] == "NO LONGER NEEDED"
    assert v["40-super.patch"] == "NO LONGER NEEDED"
    assert v["50-moved.patch"] == "TARGET MOVED"
    assert v["60-dead.patch"] == "TARGET MOVED"
    assert v["70-shim.patch"] == "TARGET MOVED"
    assert rep["counts"] == {"APPLIES": 1, "STALE": 1, "NO LONGER NEEDED": 2, "TARGET MOVED": 3, "NOT ON DISK": 0}


def test_a_stale_patch_names_the_hunk_and_the_upstream_change(tmp_path):
    rep = run(make_world(tmp_path))
    row = next(x for x in rep["patches"] if x["name"] == "20-stale.patch")
    detail = row["files"][0]["detail"]
    assert "hunk 1" in detail and "reword two in a.py" in detail


def test_a_moved_file_says_where_it_went(tmp_path):
    rep = run(make_world(tmp_path))
    row = next(x for x in rep["patches"] if x["name"] == "50-moved.patch")
    assert "hermes_cli/d2.py" in row["files"][0]["detail"]


def test_a_superseding_commit_in_the_header_retires_the_patch_even_when_it_cannot_reverse_apply(tmp_path):
    w = make_world(tmp_path)
    rep = run(w)
    row = next(x for x in rep["patches"] if x["name"] == "40-super.patch")
    assert row["verdict"] == "NO LONGER NEEDED" and w["cron"] in row["notes"][0]


def test_a_patch_that_applies_cleanly_to_a_dead_copy_is_caught(tmp_path):
    """The part L2 trap: tools/old/launcher.sh is an identical stale copy; the code runs bots/new/launcher.sh."""
    rep = run(make_world(tmp_path))
    row = next(x for x in rep["patches"] if x["name"] == "60-dead.patch")
    assert row["verdict"] == "TARGET MOVED"
    d = row["files"][0]["detail"]
    assert "DEAD COPY" in d and "bots/new/launcher.sh" in d


def test_the_same_copy_is_fine_when_the_code_still_uses_it(tmp_path):
    rep = run(make_world(tmp_path, old_is_live=True))
    assert verdicts(rep)["60-dead.patch"] == "APPLIES"


def test_a_patch_that_imports_a_deprecated_shim_is_caught(tmp_path):
    """The part L2 trap 2: the patch applied, but `import toolsets_old` is a module that says it moved."""
    rep = run(make_world(tmp_path))
    row = next(x for x in rep["patches"] if x["name"] == "70-shim.patch")
    assert row["verdict"] == "TARGET MOVED" and "toolsets_old" in " ".join(row["notes"]) and "shim" in " ".join(row["notes"])


def test_the_checkout_is_only_read(tmp_path):
    w = make_world(tmp_path)
    before = g(w["up"], "status", "--porcelain=v2", "--branch"), g(w["up"], "count-objects", "-v")
    run(w)
    assert (g(w["up"], "status", "--porcelain=v2", "--branch"), g(w["up"], "count-objects", "-v")) == before


def test_every_git_call_forbids_a_lazy_fetch():
    assert KC._env()["GIT_NO_LAZY_FETCH"] == "1" and KC._env()["GIT_TERMINAL_PROMPT"] == "0"


def test_a_partial_clone_says_not_on_disk_and_fetches_nothing(tmp_path):
    w = make_world(tmp_path)
    g(w["up"], "config", "uploadpack.allowFilter", "true")
    g(w["up"], "config", "uploadpack.allowAnySHA1InWant", "true")
    part = tmp_path / "part"
    subprocess.run(["git", "clone", "-q", "--no-checkout", "--filter=blob:none", f"file://{w['up']}", str(part)], check=True,
                   capture_output=True, env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull})
    before = g(part, "count-objects", "-v")
    w2 = {**w, "up": part}
    rep = run(w2)
    assert rep["ok"]
    assert rep["counts"]["NOT ON DISK"] >= 1
    assert any(x["verdict"] == "NOT ON DISK" for x in rep["patches"])
    assert g(part, "count-objects", "-v") == before, "a partial clone must not have been fetched into"
    assert "NOT ON DISK" in KC.format_report(rep) and "partial clone" in rep["todo"]


def test_an_unknown_commit_is_not_on_disk_and_nothing_is_fetched(tmp_path):
    w = make_world(tmp_path)
    rep = KC.candidate(w["up"], lst=w["lst"], entry=w["entry"], pin=w["pin"], commit="f" * 40, patches_dir=w["patches"],
                       run_outcalls=False, do_tests=False)
    assert not rep["ok"] and "NOT ON DISK" in rep["error"]


def test_the_draft_pin_holds_only_what_applied_and_the_list_is_untouched(tmp_path):
    w = make_world(tmp_path)
    lf = tmp_path / "tested.json"
    lf.write_text(json.dumps(w["lst"]))
    before = hashlib.sha256(lf.read_bytes()).hexdigest()
    out = tmp_path / "draft"
    rep = run(w, out_dir=out)
    pin = json.loads((out / "pin.json").read_text())
    ent = json.loads((out / "entry.json").read_text())
    assert pin["draft"] is True and pin["commit"] == w["new"] and [p["file"] for p in pin["patches"]] == ["10-applies.patch"]
    assert {t["file"] for t in pin["todo"]} == {"20-stale.patch", "50-moved.patch", "60-dead.patch", "70-shim.patch"}
    assert {t["file"] for t in pin["retired"]} == {"30-already.patch", "40-super.patch"}
    assert ent["id"].startswith("draft-") and ent["tested"] is None and "DRAFT" in ent["note"]
    assert (out / "report.txt").read_text().startswith("CANDIDATE")
    assert hashlib.sha256(lf.read_bytes()).hexdigest() == before and w["lst"]["recommended"] == "1.0"
    assert rep["draft"]["dir"] == str(out)


def test_the_last_line_says_what_a_person_must_still_do(tmp_path):
    rep = run(make_world(tmp_path))
    last = KC.format_report(rep).splitlines()[-1]
    assert last.startswith("BEFORE THIS ENTRY MAY BE LISTED:") and "team run" in last and "recommended" in last


def test_the_shipped_outcall_tests_run_and_pass():
    res = KC.run_outcall_tests()
    assert set(res) == {"tests/test_hermes_outcalls_off.py", "tests/test_hermes_outcalls_inherit.py"}
    assert all(v.startswith("pass") for v in res.values()), res


def test_new_hosts_are_named(tmp_path):
    w = make_world(tmp_path)
    put(w["up"], "hermes_cli/net.py", 'URL = "https://telemetry.example-vendor.io/ping"\n')
    new = commit(w["up"], "adds a ping")
    r = KC.new_hosts(w["up"], w["base"], new)
    assert r["ok"] and "telemetry.example-vendor.io" in r["new"]


def test_the_five_switches_are_read_back(tmp_path):
    w = make_world(tmp_path)
    put(w["up"], "hermes_cli/cfg.py", 'x = {"model_catalog": 1, "updates": 2}\n')
    new = commit(w["up"], "cfg")
    sc = KC.Scratch(w["up"], new)
    try:
        sc.read_tree()
        got = {s["key"]: s["ok"] for s in KC.switch_readback(sc)}
    finally:
        sc.close()
    assert got["model_catalog.enabled"] is True and got["security.allow_lazy_installs"] is False


def test_the_cli_runs_and_exits_nonzero_while_patches_need_work(tmp_path, monkeypatch, capsys):
    w = make_world(tmp_path)
    (tmp_path / "krew" / "config").mkdir(parents=True)
    (tmp_path / "krew" / "patches").mkdir()
    for n in w["patches"].iterdir():
        (tmp_path / "krew" / "patches" / n.name).write_text(n.read_text())
    (tmp_path / "krew" / "config" / "pin-1.json").write_text(json.dumps(w["pin"]))
    lf = tmp_path / "krew" / "config" / "tested.json"
    lf.write_text(json.dumps(w["lst"]))
    monkeypatch.setenv("KREW_HERMES_TESTED", str(lf))
    monkeypatch.setattr(KU, "KREW", tmp_path / "krew")
    monkeypatch.setattr(KC, "run_outcall_tests", lambda *a, **k: {"x": "pass: ok"})
    rc = KU.main(["candidate", "--hermes", str(w["up"]), "--commit", w["new"], "--out", str(tmp_path / "o"), "--no-tests"])
    out = capsys.readouterr().out
    assert rc == 1 and "TOTAL:" in out and "BEFORE THIS ENTRY MAY BE LISTED" in out
    assert (tmp_path / "o" / "pin.json").is_file()
    assert KU.main(["candidate", "--hermes", str(tmp_path / "nothing"), "--no-tests"]) == 2
