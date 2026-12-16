"""k29 part L6: what the old M&S routine did that Krew's routine lacked and that matters to a product a stranger runs.

 b. the person's own edits no patch carries are NAMED (check, the box's hover) and the pull says where they go and how to
    get them back
 c1. the standing pin check holds a checkout against the patch series of the tested-list entry it is AT (it used to hold a
     Hermes 1.0 checkout against the 0.21.4 series and file a "lost patch" card for every patch)
 c2. a kanban worker may not move the Hermes checkout (the 09-26 lesson of the old routine)
 3.  crew/scripts/hermes-tree.py `update` is retired: ONE update road
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

from test_krew_hermes_update import LookupStub, _git, world  # noqa: F401  (the fixture)

ROOT = Path(__file__).resolve().parents[1]


def test_check_names_the_edits_no_patch_carries(world):
    m, h = world["m"], world["hermes"]
    _git(h, "fetch", "-q", str(world["remote"]), world["B"])
    _git(h, "checkout", "-q", "--detach", world["B"])                      # B is listed and recommended; its patches are not fitted
    (h / "hermes_cli" / "b.py").write_text("my own edit\n")                 # b.py: no patch of B's series touches it
    r = m.evaluate(h)
    assert r["uncovered"]["files"] == ["hermes_cli/b.py"] and r["uncovered"]["known_series"] is True
    assert "1 edit(s) of yours that no Krew patch carries: hermes_cli/b.py" in r["what_to_do"]
    assert "git stash" in r["what_to_do"] and "stash apply" in r["what_to_do"] and str(h) in r["what_to_do"]
    assert "stash apply" in r["notice"]["hover"] and "hermes_cli/b.py" in r["notice"]["hover"]


def test_off_the_list_every_changed_file_is_the_persons(world):
    m, h = world["m"], world["hermes"]
    (h / "hermes_cli" / "c.py").write_text("y\n")
    _git(h, "add", "-A")
    _git(h, "commit", "-q", "-m", "moved by hand")
    (h / "hermes_cli" / "a.py").write_text("my own edit\n")
    r = m.evaluate(h)
    assert r["state"] == "off-list" and r["uncovered"]["files"] == ["hermes_cli/a.py"] and r["uncovered"]["known_series"] is False
    assert "stash apply" in r["notice"]["hover"]


def test_a_file_a_patch_touches_but_edited_beyond_the_series_is_named_as_beyond(world):
    m, h = world["m"], world["hermes"]
    kp = m.krew_patch()
    pin = json.loads((world["kt"] / "config" / "pin-a.json").read_text())
    assert kp.cmd_apply(h, pin) == 0
    r = m.evaluate(h)
    assert r["uncovered"] == {"files": [], "beyond": [], "known_series": True}, "the series' own changes are carried, not uncovered"
    f = h / "hermes_cli" / "a.py"
    f.write_text(f.read_text() + "extra of mine\n")
    r = m.evaluate(h)
    assert r["uncovered"]["beyond"] == ["hermes_cli/a.py"]


def test_the_pull_says_where_the_edits_went_and_how_to_get_them_back(world):
    m, h = world["m"], world["hermes"]
    (h / "hermes_cli" / "a.py").write_text("my own edit\n")
    r = m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"), remote=str(world["remote"]))
    s = next(x for x in r["steps"] if x["step"] == "stash")
    assert f"git -C {h} stash apply " in s["detail"] and r["stash"]["files"] == ["hermes_cli/a.py"]
    sha = r["stash"]["sha"]
    # the printed way back names a real stash that holds the edit (git's exit code for a refused apply differs by version: 1 or 128)
    shown = subprocess.run(["git", "-C", str(h), "stash", "show", "--name-only", sha[:10]], capture_output=True, text=True)
    assert shown.returncode == 0 and "hermes_cli/a.py" in shown.stdout
    ap = subprocess.run(["git", "-C", str(h), "stash", "apply", sha[:10]], capture_output=True, text=True)
    assert ap.returncode in (0, 1) or (ap.returncode == 128 and "would be overwritten" in ap.stderr)


def test_a_clean_checkout_has_nothing_uncovered_and_no_words(world):
    m, h = world["m"], world["hermes"]
    assert m.evaluate(h)["uncovered"]["files"] == []
    assert m.uncovered_words({"files": [], "beyond": []}, h) == ""


# --------------------------------------------------------------------------------------------------- c2 the crew guard

def test_a_kanban_worker_may_not_pull(world, monkeypatch):
    m, h = world["m"], world["hermes"]
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_abc123")
    before = _git(h, "rev-parse", "HEAD")
    r = m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"), remote=str(world["remote"]))
    assert not r["ok"] and r["failed_step"] == "guard" and "needs_input" in r["steps"][0]["detail"]
    assert _git(h, "rev-parse", "HEAD") == before and "refs/krew/rescue-" not in _git(h, "for-each-ref")
    assert m.pull(h, yes=False, refresh=LookupStub())["ok"], "a plan stays free"
    monkeypatch.setenv("KREW_HERMES_UPDATE_CREW_GUARD", "0")
    assert m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"), remote=str(world["remote"]))["done"]


# --------------------------------------------------------------------------------------------------- c1 the pin check

def _pc():
    loader = SourceFileLoader("krew_pin_check_l6", str(ROOT / "crew" / "scripts" / "krew-pin-check.py"))
    m = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(m)
    return m


def _g(d, *a):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@l", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@l",
           "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True, env=env).stdout.strip()


def test_the_pin_check_holds_a_checkout_against_the_series_of_the_entry_it_is_at(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".hermes").mkdir(parents=True)
    monkeypatch.setenv("KREW_REAL_HOME", str(home))
    for k in ("HERMES_PATCH_QUEUE", "HERMES_TREE", "KREW_HERMES_TESTED"):
        monkeypatch.delenv(k, raising=False)
    kroot = tmp_path / "krew"
    (kroot / "crew").mkdir(parents=True)
    (kroot / "config").mkdir()
    (kroot / "patches" / "hermes-1.0").mkdir(parents=True)
    tree = tmp_path / "hermes-agent"
    tree.mkdir()
    _g(tree, "init", "-q", "-b", "main")
    (tree / "w.py").write_text("a = 1\nb = 2\nc = 3\n")
    _g(tree, "add", "-A")
    _g(tree, "commit", "-q", "-m", "upstream")
    head = _g(tree, "rev-parse", "HEAD")
    (tree / "w.py").write_text("a = 1\nb = 2  # krew\nc = 3\n")
    new_series = "# why: x\n" + _g(tree, "diff") + "\n"
    _g(tree, "checkout", "-q", "--", "w.py")
    (kroot / "patches" / "hermes-1.0" / "50-x.patch").write_text(new_series)          # the 1.0 series, for THIS commit
    (kroot / "patches" / "50-old.patch").write_text(                                   # the 0.21.4 series: not for this commit
        "diff --git a/model_tools.py b/model_tools.py\n--- a/model_tools.py\n+++ b/model_tools.py\n@@ -1,1 +1,1 @@\n-x\n+y\n")
    (kroot / "config" / "pin-1.json").write_text(json.dumps({"commit": head, "patches": [{"file": "hermes-1.0/50-x.patch"}]}))
    (kroot / "config" / "hermes-tested.json").write_text(json.dumps({"entries": [
        {"id": "1.0", "commit": head, "pin_file": "config/pin-1.json"}]}))
    _g(tree, "apply", str(kroot / "patches" / "hermes-1.0" / "50-x.patch"))              # the tree carries its own series
    m = _pc()
    m.ROOT = kroot / "crew"
    assert m.check_hermes_tree_patches(tree=tree) == [], "a 1.0 checkout must not be held against the 0.21.4 series"
    _g(tree, "checkout", "-q", "--", "w.py")                                             # something wipes the patch
    f = m.check_hermes_tree_patches(tree=tree)
    assert len(f) == 1 and "50-x.patch" in f[0]
    # a checkout on no listed commit keeps the old rule (top-level patches/)
    (tree / "z.py").write_text("z\n")
    _g(tree, "add", "-A")
    _g(tree, "commit", "-q", "-m", "off the list")
    f = m.check_hermes_tree_patches(tree=tree)
    assert len(f) == 1 and "50-old.patch" in f[0]


# --------------------------------------------------------------------------------------------------- 3 one update road

def _tree_script():
    spec = importlib.util.spec_from_file_location("hermes_tree_l6", ROOT / "crew" / "scripts" / "hermes-tree.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_hermes_tree_update_is_retired_with_a_pointer_and_a_switch(capsys, monkeypatch):
    ht = _tree_script()
    monkeypatch.delenv("KREW_HERMES_TREE_LEGACY_UPDATE", raising=False)
    monkeypatch.delenv("HERMES_KANBAN_TASK", raising=False)
    assert ht.main(["update", "--dry-run"]) == 6
    err = capsys.readouterr().err
    assert "retired" in err and "krew-hermes-update.py pull" in err and "KREW_HERMES_TREE_LEGACY_UPDATE=1" in err
    assert "KREW_HERMES_TREE_LEGACY_UPDATE" in (ROOT / "crew" / "scripts" / "hermes-tree.py").read_text()


def test_nothing_in_krew_starts_hermes_tree_update():
    """Searched: units, scripts, crew, window, ms, skills, docs. The only mentions are comments, tests and the script itself."""
    rx = re.compile(r"hermes-tree(?:\.py)?[\"',\s]+update\b")
    hits = []
    for sub in ("units", "crew/units", "systemd", "scripts", "window", "ms", "skills", "rails", "panel", "plugins", "install.sh"):
        base = ROOT / sub
        files = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file() and p.suffix in (".service", ".timer", ".path", ".sh", ".py", ".json")] if base.exists() else []
        for p in files:
            for n, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if rx.search(ln) and not ln.lstrip().startswith(("#", '"""', "*")):
                    hits.append(f"{p.relative_to(ROOT)}:{n}: {ln.strip()[:100]}")
    for p in list((ROOT / "crew" / "units").glob("*")) if (ROOT / "crew" / "units").exists() else []:
        assert "hermes-tree.py update" not in p.read_text(encoding="utf-8", errors="replace"), p
    code_hits = [h for h in hits if not h.startswith(("scripts/krew_install_init.py", "scripts/krew-hermes-update.py", "rails/why_before_fix.py"))]
    assert code_hits == [], code_hits
