"""The tested list's second entry: Hermes main at f2408d72c978 (1.0.0-53), its own patch series under patches/hermes-1.0/.

The 1.0.0-53 entry is the recommended one since part L5 (the real-run proof: a fresh fenced install, a job, zero guard entries); 0.21.4 stays listed. krew-patch.py and
krew-hermes-update.py work with either entry: the pin is the one whose commit the checkout is at."""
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
LIST = json.loads((ROOT / "config" / "hermes-tested.json").read_text(encoding="utf-8"))
PIN_OLD = json.loads((ROOT / "config" / "hermes-pin.json").read_text(encoding="utf-8"))
PIN_NEW = json.loads((ROOT / "config" / "hermes-pin-1.0.json").read_text(encoding="utf-8"))
D1 = ROOT / "patches" / "hermes-1.0"


def _load(name: str, fname: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / fname)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _git(d: Path, *a: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "krew-test@localhost",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "krew-test@localhost", "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True, env=env).stdout.strip()


# ------------------------------------------------------------------------------------------------- the files

def test_list_has_both_entries_and_recommends_the_new_one():
    ids = [e["id"] for e in LIST["entries"]]
    assert ids == ["0.21.4", "1.0.0-53"]                      # oldest to newest
    assert LIST["recommended"] == "1.0.0-53"                    # flipped in part L5
    new = LIST["entries"][1]
    assert new["pin_file"] == "config/hermes-pin-1.0.json"
    for k in ("commit", "describe", "version", "repo"):
        assert new[k] == PIN_NEW[k], k
    assert len(new["commit"]) == 40 and new["commit"].startswith("f2408d72c978")


def test_second_series_matches_its_pin_file_in_order_with_sha256():
    series = (D1 / "series").read_text(encoding="utf-8").split()
    assert [e["file"] for e in PIN_NEW["patches"]] == ["hermes-1.0/" + s for s in series]
    assert sorted(series) == sorted(p.name for p in D1.glob("*.patch"))
    for e in PIN_NEW["patches"]:
        assert hashlib.sha256((ROOT / "patches" / e["file"]).read_bytes()).hexdigest() == e["sha256"], e["file"]
    assert series == sorted(series, key=lambda s: s)            # the same string order as the 0.21.4 series


def test_every_second_series_patch_says_why_its_base_and_what_moved():
    for e in PIN_NEW["patches"]:
        head = (ROOT / "patches" / e["file"]).read_text(encoding="utf-8").split("\ndiff --git", 1)[0]
        assert "# why: " in head and f"# base: hermes-agent {PIN_NEW['commit'][:12]}" in head, e["file"]
        assert "# recut: " in head, e["file"]


NEW_ONLY = {"240-network-outcalls-switch.patch", "250-network-outcalls-inherit.patch"}   # in the 1.0 series only (parts L3, L5); 0.21.4 has no twin. Retired in part L8 and put back the same day: the settings alone leave a hole
L8_RETIRED = {"110-kanban-test-isolation.patch", "220-searxng-query-guard.patch", "50-kanban-lean-spawn.patch", "70-kanban-sticky-park-cap-ceiling.patch", "75-kanban-decompose-depth.patch",
              "120-subdirectory-hints-switch.patch", "130-tool-search-eager-list.patch", "160-toolset-cache-custom-names.patch",
              "161-test-plugin-toolset-cache-custom-names.patch"}


def test_second_series_is_the_first_one_minus_the_retired_with_reasons():
    old = {Path(e["file"]).name for e in PIN_OLD["patches"]}
    new = {Path(e["file"]).name for e in PIN_NEW["patches"]} - NEW_ONLY
    retired = {r["file"] for r in PIN_NEW["retired"]}
    assert new <= old and retired <= old and new | retired == old and not (new & retired)
    assert retired == {"140-cron-worker-bootstrap.patch", "150-npm-vuln-clear.patch",
                       "180-brace-expansion-5012.patch", "190-undici-6290.patch"} | L8_RETIRED
    assert all(len(r["why"]) > 40 for r in PIN_NEW["retired"])


def test_the_old_series_files_stay_where_they_were():
    assert (ROOT / "patches" / "series").read_text().split() == [e["file"] for e in PIN_OLD["patches"]]
    assert sorted(p.name for p in (ROOT / "patches").glob("*.patch")) == sorted(e["file"] for e in PIN_OLD["patches"])


def test_second_series_is_in_the_package_manifest():
    pk = json.loads((ROOT / "config" / "krew-packages.json").read_text())
    text = json.dumps(pk)
    for needle in ("patches/hermes-1.0/series", "patches/*.patch", "config/hermes-pin-1.0.json"):   # `*` crosses the folder
        assert needle in text, needle


def test_no_person_word_for_crissa_in_the_new_files():
    for p in [ROOT / "config" / "hermes-pin-1.0.json", D1 / "series", *D1.glob("*.patch")]:
        text = p.read_text(encoding="utf-8")
        head = text.split("\ndiff --git", 1)[0]               # the header lines are ours; the diff bodies are Hermes's
        for w in (" she ", " her "):
            assert w not in head.lower(), (p.name, w)


# ------------------------------------------------------------------------------------------------- the pin follows the checkout

@pytest.fixture
def two(tmp_path, monkeypatch):
    """A tiny Hermes with commits A and B; a tmp Krew with a series for each, a tested list naming both."""
    repo = tmp_path / "hermes"
    (repo / "hermes_cli").mkdir(parents=True)
    (repo / "hermes_cli" / "a.py").write_text("one\ntwo\nthree\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "A")
    A = _git(repo, "rev-parse", "HEAD")
    (repo / "hermes_cli" / "a.py").write_text("one\ntwo\nthree\nfour\n")
    _git(repo, "commit", "-q", "-am", "B")
    B = _git(repo, "rev-parse", "HEAD")
    kt = tmp_path / "krew"
    (kt / "config").mkdir(parents=True)
    (kt / "patches" / "sub").mkdir(parents=True)
    pa = ("# why: a\n\ndiff --git a/hermes_cli/a.py b/hermes_cli/a.py\n--- a/hermes_cli/a.py\n+++ b/hermes_cli/a.py\n"
          "@@ -1,3 +1,3 @@\n one\n-two\n+TWO\n three\n")
    pb = ("# why: b\n\ndiff --git a/hermes_cli/a.py b/hermes_cli/a.py\n--- a/hermes_cli/a.py\n+++ b/hermes_cli/a.py\n"
          "@@ -1,4 +1,4 @@\n one\n-two\n+2\n three\n four\n")
    (kt / "patches" / "10-a.patch").write_text(pa)
    (kt / "patches" / "sub" / "10-b.patch").write_text(pb)

    def pin(c, v, f, text):
        return {"repo": "x", "commit": c, "describe": "d" + v, "version": v,
                "patches": [{"file": f, "sha256": hashlib.sha256(text.encode()).hexdigest(), "tests": []}]}
    (kt / "config" / "hermes-pin.json").write_text(json.dumps(pin(A, "1", "10-a.patch", pa)))
    (kt / "config" / "hermes-pin-2.json").write_text(json.dumps(pin(B, "2", "sub/10-b.patch", pb)))
    lst = {"recommended": "1", "entries": [
        {"id": "1", "version": "1", "commit": A, "pin_file": "config/hermes-pin.json"},
        {"id": "2", "version": "2", "commit": B, "pin_file": "config/hermes-pin-2.json"}]}
    (kt / "config" / "hermes-tested.json").write_text(json.dumps(lst))
    m = _load("krew_patch_two", "krew-patch.py")
    for k, v in (("REPO", kt), ("PATCHES", kt / "patches"), ("PIN_FILE", kt / "config" / "hermes-pin.json"),
                 ("DEFAULT_PIN_FILE", kt / "config" / "hermes-pin.json"), ("TESTED_FILE", kt / "config" / "hermes-tested.json")):
        monkeypatch.setattr(m, k, v)
    monkeypatch.delenv("KREW_HERMES_TESTED", raising=False)
    return m, repo, A, B


def run(m, *argv):
    try:
        return m.main(list(argv)), ""
    except SystemExit as e:
        return 1, str(e.code if e.code is not None else "")


def test_each_commit_is_judged_by_its_own_series_and_round_trips(two):
    m, repo, A, B = two
    a = repo / "hermes_cli" / "a.py"
    assert run(m, "apply", "--hermes", str(repo))[0] == 0            # HEAD is B: the second series
    assert a.read_text() == "one\n2\nthree\nfour\n"
    assert run(m, "status", "--hermes", str(repo))[0] == 0
    assert run(m, "revert", "--hermes", str(repo))[0] == 0
    assert _git(repo, "status", "--porcelain") == ""
    _git(repo, "checkout", "-q", "--detach", A)                       # now the first series
    assert run(m, "apply", "--hermes", str(repo))[0] == 0
    assert a.read_text() == "one\nTWO\nthree\n"
    assert run(m, "revert", "--hermes", str(repo))[0] == 0
    assert _git(repo, "status", "--porcelain") == ""


def test_pin_flag_names_an_entry_and_refuses_the_wrong_commit(two):
    m, repo, A, B = two
    rc, msg = run(m, "apply", "--hermes", str(repo), "--pin", "1")   # HEAD is B, the pin says A
    assert rc == 1 and "version mismatch" in msg and "Nothing was changed" in msg
    rc, msg = run(m, "apply", "--hermes", str(repo), "--pin", "9")
    assert rc == 1 and "no such tested entry" in msg and "1, 2" in msg
    assert run(m, "apply", "--hermes", str(repo), "--pin", "2")[0] == 0


def test_a_commit_on_no_entry_is_judged_by_the_shipped_pin(two):
    m, repo, A, B = two
    (repo / "hermes_cli" / "c.py").write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "C")
    rc, msg = run(m, "apply", "--hermes", str(repo))
    assert rc == 1 and "version mismatch" in msg and "d1" in msg       # names the shipped pin's describe


def test_the_shipped_files_pick_the_second_pin_at_its_commit():
    m = _load("krew_patch_ship", "krew-patch.py")
    # by id (what the update tool and the installer use); the by-commit road is the fixture tests above
    assert m.pin_for(None, "1.0.0-53")["commit"] == PIN_NEW["commit"]
    assert m.pin_for(None, "0.21.4")["commit"] == PIN_OLD["commit"]
    assert m.pin_for(None)["commit"] == PIN_OLD["commit"]


@pytest.mark.skipif(not os.environ.get("KREW_HERMES_PIN_TREE_1_0")
                    or not (Path(os.environ.get("KREW_HERMES_PIN_TREE_1_0", "/nonexistent")) / ".git").exists(),
                    reason="set KREW_HERMES_PIN_TREE_1_0 to a Hermes checkout that has f2408d72c978 (it is cloned, never changed)")
def test_the_real_second_series_applies_reads_back_and_reverts_byte_equal(tmp_path):
    src = os.environ["KREW_HERMES_PIN_TREE_1_0"]
    tree = tmp_path / "hermes"
    subprocess.run(["git", "clone", "-q", "--shared", src, str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "checkout", "-q", "--force", PIN_NEW["commit"]], check=True)
    kp = [sys.executable, str(ROOT / "scripts" / "krew-patch.py")]
    before = _git(tree, "rev-parse", "HEAD^{tree}")
    r = subprocess.run([*kp, "apply", "--hermes", str(tree)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    st = subprocess.run([*kp, "status", "--hermes", str(tree)], capture_output=True, text=True).stdout
    n = len(PIN_NEW["patches"])
    assert f"applied  {n} of {n} in the tree" in st
    r = subprocess.run([*kp, "revert", "--hermes", str(tree)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    _git(tree, "add", "-A")
    assert _git(tree, "write-tree") == before                        # byte-equal to the pin


# ------------------------------------------------------------------------------------------------- update tool + installer

def test_pull_target_names_any_listed_entry_and_refuses_an_unlisted_one():
    u = _load("krew_update_two", "krew-hermes-update.py")
    assert u.target_entry(LIST, None)["id"] == "1.0.0-53"             # the recommended one
    assert u.target_entry(LIST, "1.0.0-53")["commit"] == PIN_NEW["commit"]
    assert u.target_entry(LIST, "1.0.0")["id"] == "1.0.0-53"          # by version too
    with pytest.raises(ValueError) as e:
        u.target_entry(LIST, "9.9")
    assert "0.21.4" in str(e.value) and "1.0.0-53" in str(e.value)
    assert u.main(["pull", "--hermes", str(ROOT / "nowhere"), "--target", "9.9"]) == 2


def test_a_checkout_on_the_second_entry_reads_as_a_tested_version():
    u = _load("krew_update_three", "krew-hermes-update.py")
    here = u.entry_for(LIST, PIN_NEW["commit"])
    assert here and here["id"] == "1.0.0-53" and u.pin_of(here)["commit"] == PIN_NEW["commit"]


def test_the_installer_follows_recommended_and_falls_back_to_the_pin_file():
    init = _load("krew_install_init_two", "krew_install_init.py")
    assert init.recommended_pin()["commit"] == PIN_NEW["commit"]      # recommended is 1.0.0-53
