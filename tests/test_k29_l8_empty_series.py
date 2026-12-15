"""Part L8 step 4: the update routine works with a SHORT series and with an EMPTY one (a Hermes that carries every
change Krew needs). A tested entry whose pin lists no patches checks, pulls, patches and reads back like any other."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _git(d: Path, *a: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "krew-test@localhost",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "krew-test@localhost", "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True, env=env).stdout.strip()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Lookup:
    def __call__(self, *a, **k):
        return "ok", "asked"


@pytest.fixture
def world(tmp_path, monkeypatch):
    up = tmp_path / "up"
    (up / "hermes_cli").mkdir(parents=True)
    (up / "hermes_cli" / "a.py").write_text("one\n")
    _git(up, "init", "-q", "-b", "main")
    _git(up, "add", "-A")
    _git(up, "commit", "-q", "-m", "A")
    A = _git(up, "rev-parse", "HEAD")
    (up / "hermes_cli" / "a.py").write_text("one\ntwo\n")
    _git(up, "add", "-A")
    _git(up, "commit", "-q", "-m", "B")
    B = _git(up, "rev-parse", "HEAD")
    remote = tmp_path / "remote.git"
    _git(tmp_path, "clone", "-q", "--bare", str(up), str(remote))
    _git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
    h = tmp_path / "hermes"
    h.mkdir()
    _git(h, "init", "-q", "-b", "main")
    _git(h, "fetch", "-q", str(remote), A)
    _git(h, "checkout", "-q", "--detach", A)
    kt = tmp_path / "krew"
    (kt / "patches").mkdir(parents=True)
    (kt / "config").mkdir()
    for n, c, v in (("a", A, "1.0"), ("b", B, "2.0")):
        (kt / "config" / f"pin-{n}.json").write_text(json.dumps(
            {"repo": str(remote), "commit": c, "describe": "v" + v, "version": v, "patches": [], "retired": []}))
    lf = kt / "config" / "tested.json"
    lf.write_text(json.dumps({"schema": "krew-hermes-tested/v1", "recommended": "2.0", "entries": [
        {"id": "1.0", "version": "1.0", "commit": A, "repo": str(remote), "pin_file": "config/pin-a.json"},
        {"id": "2.0", "version": "2.0", "commit": B, "repo": str(remote), "pin_file": "config/pin-b.json"}]}))
    kh = tmp_path / "kh"
    kh.mkdir()
    monkeypatch.setenv("KREW_HOME", str(kh))
    monkeypatch.setenv("KREW_HERMES_TESTED", str(lf))
    monkeypatch.delenv("KREW_HERMES_UPDATE", raising=False)
    monkeypatch.delenv("KREW_HERMES_REMOTE", raising=False)
    m = _load("krew_hermes_update_l8", "scripts/krew-hermes-update.py")
    m.KREW = kt
    m.krew_patch().PATCHES = kt / "patches"
    return {"m": m, "h": h, "A": A, "B": B, "kt": kt, "remote": remote}


def test_an_empty_series_checks_applies_reads_back_and_reverts(world):
    kp = world["m"].krew_patch()
    pin = json.loads((world["kt"] / "config" / "pin-a.json").read_text())
    assert kp.cmd_check(world["h"], pin) == 0
    assert kp.cmd_apply(world["h"], pin) == 0
    assert kp.cmd_revert(world["h"], pin) == 0
    assert _git(world["h"], "status", "--porcelain") == ""


def test_the_check_reads_current_and_update_available_with_no_patches(world):
    m, h = world["m"], world["h"]
    assert m.evaluate(h)["state"] == "update"
    _git(h, "fetch", "-q", str(world["remote"]), world["B"])
    _git(h, "checkout", "-q", "--detach", world["B"])
    assert m.evaluate(h)["state"] == "current"


def test_a_pull_moves_the_checkout_with_no_patches_on_either_side(world):
    m, h = world["m"], world["h"]
    r = m.pull(h, yes=True, refresh=Lookup(), patch_tests=lambda d, p: (True, "none"), remote=str(world["remote"]))
    assert r["ok"] and r["done"], r
    assert _git(h, "rev-parse", "HEAD") == world["B"]
    assert m.evaluate(h)["state"] == "current"


def test_the_real_series_matches_the_pin_and_every_retired_patch_is_gone_from_it():
    pin = json.loads((ROOT / "config" / "hermes-pin-1.0.json").read_text())
    series = (ROOT / "patches" / "hermes-1.0" / "series").read_text().split()
    assert [e["file"].split("/")[-1] for e in pin["patches"]] == series
    assert len(series) == 7
    retired = {e["file"].split("/")[-1] for e in pin["retired"] if "file" in e}
    assert not retired & set(series)
    for e in pin["patches"]:
        assert e["upstream_draft"].startswith("UPSTREAM-PR-DRAFTS-HERMES-") and e["stays_because"]
    note = next(x for x in json.loads((ROOT / "config" / "hermes-tested.json").read_text())["entries"]
                if x["commit"] == pin["commit"])["note"]
    assert "7 patches" in note


def test_the_pin_check_holds_an_empty_series_to_its_own_folder_not_the_old_default(tmp_path, monkeypatch):
    """A pin with no patches named no folder before; the check then fell back to patches/ (the 0.21.4 series) and
    filed a 'lost krew patch' card for every one of them. A pin now names `series_dir`."""
    m = _load("krew_pin_check_l8", "crew/scripts/krew-pin-check.py")
    root = tmp_path / "krew"
    (root / "crew").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "patches" / "hermes-9").mkdir(parents=True)
    (root / "patches" / "hermes-9" / "series").write_text("")
    (root / "patches" / "old.patch").write_text("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n")
    tree = tmp_path / "hermes"
    tree.mkdir()
    _git(tree, "init", "-q", "-b", "main")
    (tree / "x").write_text("a\n")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "c")
    head = _git(tree, "rev-parse", "HEAD")
    (root / "config" / "pin-9.json").write_text(json.dumps({"commit": head, "patches": [], "series_dir": "hermes-9"}))
    (root / "config" / "hermes-tested.json").write_text(json.dumps(
        {"entries": [{"id": "9", "commit": head, "pin_file": "config/pin-9.json"}]}))
    monkeypatch.setenv("KREW_HERMES_TESTED", str(root / "config" / "hermes-tested.json"))
    monkeypatch.delenv("HERMES_PATCH_QUEUE", raising=False)
    monkeypatch.setattr(m, "ROOT", root / "crew")
    assert m._listed_queue(tree) == root / "patches" / "hermes-9"
    assert m.check_hermes_tree_patches(tree=tree) == []
