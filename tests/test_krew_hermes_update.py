"""krew-hermes-update.py (k29 part L1): the check reads and compares, the pull is one routine that puts the old state back.

Everything runs on tiny git repos in tmp_path: version A (listed, older), version B (listed, newer, recommended), a bare
repo standing in for the Hermes remote, a stub for the lookup lane. No test touches a network, ~/.krew or a real Hermes.
"""
from __future__ import annotations

import hashlib
import http.server
import importlib.util
import json
import os
import socket
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def mod():
    spec = importlib.util.spec_from_file_location("krew_hermes_update", ROOT / "scripts" / "krew-hermes-update.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _git(d: Path, *a: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "krew-test@localhost",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "krew-test@localhost", "GIT_CONFIG_GLOBAL": os.devnull}
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True, env=env).stdout.strip()


def _pin(commit, version, pdir, names, tests=()):
    return {"repo": "x", "commit": commit, "describe": "v" + version, "version": version,
            "patches": [{"file": n, "sha256": hashlib.sha256((pdir / n).read_bytes()).hexdigest(), "tests": list(tests)}
                        for n in names]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A upstream with versions A and B; a checkout on A (B not in it); a bare remote with both; Krew's tree with pins."""
    up = tmp_path / "upstream"
    (up / "hermes_cli").mkdir(parents=True)
    (up / "hermes_cli" / "a.py").write_text("one\ntwo\nthree\n")
    _git(up, "init", "-q", "-b", "main")
    _git(up, "add", "-A")
    _git(up, "commit", "-q", "-m", "A")
    A = _git(up, "rev-parse", "HEAD")
    (up / "hermes_cli" / "a.py").write_text("one\ntwo\nthree\nfour\n")
    (up / "hermes_cli" / "b.py").write_text("x\n")
    _git(up, "add", "-A")
    _git(up, "commit", "-q", "-m", "B")
    B = _git(up, "rev-parse", "HEAD")
    remote = tmp_path / "remote.git"
    _git(tmp_path, "clone", "-q", "--bare", str(up), str(remote))
    _git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
    hermes = tmp_path / "hermes"
    hermes.mkdir()
    _git(hermes, "init", "-q", "-b", "main")
    _git(hermes, "fetch", "-q", str(remote), A)
    _git(hermes, "checkout", "-q", "--detach", A)
    # Krew's tree: patches/, config/ pin files + tested list
    kt = tmp_path / "krew"
    (kt / "patches").mkdir(parents=True)
    (kt / "config").mkdir()
    (kt / "patches" / "10-a.patch").write_text(
        "diff --git a/hermes_cli/a.py b/hermes_cli/a.py\n--- a/hermes_cli/a.py\n+++ b/hermes_cli/a.py\n"
        "@@ -1,3 +1,3 @@\n one\n-two\n+TWO\n three\n")
    (kt / "patches" / "10-b.patch").write_text(
        "diff --git a/hermes_cli/a.py b/hermes_cli/a.py\n--- a/hermes_cli/a.py\n+++ b/hermes_cli/a.py\n"
        "@@ -1,4 +1,4 @@\n one\n-two\n+TWO\n three\n four\n")
    (kt / "patches" / "10-b.patch").write_text((kt / "patches" / "10-b.patch").read_text()
        + "diff --git a/hermes_cli/new.py b/hermes_cli/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/hermes_cli/new.py\n"
        "@@ -0,0 +1 @@\n+created by the series\n")
    (kt / "patches" / "20-bad.patch").write_text(
        "diff --git a/hermes_cli/a.py b/hermes_cli/a.py\n--- a/hermes_cli/a.py\n+++ b/hermes_cli/a.py\n"
        "@@ -1,4 +1,4 @@\n nothing\n-like\n+this\n four\n")
    pdir = kt / "patches"
    (kt / "config" / "pin-a.json").write_text(json.dumps(_pin(A, "1.0", pdir, ["10-a.patch"])))
    (kt / "config" / "pin-b.json").write_text(json.dumps(_pin(B, "2.0", pdir, ["10-b.patch"])))
    (kt / "config" / "pin-bad.json").write_text(json.dumps(_pin(B, "2.0", pdir, ["20-bad.patch"])))
    lst = {"schema": "krew-hermes-tested/v1", "recommended": "2.0", "entries": [
        {"id": "1.0", "version": "1.0", "commit": A, "repo": str(remote), "pin_file": "config/pin-a.json"},
        {"id": "2.0", "version": "2.0", "commit": B, "repo": str(remote), "pin_file": "config/pin-b.json"}]}
    lf = kt / "config" / "tested.json"
    lf.write_text(json.dumps(lst))
    kh = tmp_path / "krewhome"
    kh.mkdir()
    monkeypatch.setenv("KREW_HOME", str(kh))
    monkeypatch.setenv("KREW_HERMES_TESTED", str(lf))
    monkeypatch.delenv("KREW_HERMES_UPDATE", raising=False)
    monkeypatch.delenv("KREW_HERMES_REMOTE", raising=False)
    m = mod()
    m.KREW = kt
    m.krew_patch().PATCHES = pdir
    return {"m": m, "hermes": hermes, "A": A, "B": B, "kt": kt, "lf": lf, "kh": kh, "remote": remote, "lst": lst,
            "pdir": pdir}


def A_applied(w):
    """Put version A's patch on the checkout (as a Krew install carries it)."""
    kp = w["m"].krew_patch()
    pin = json.loads((w["kt"] / "config" / "pin-a.json").read_text())
    assert kp.cmd_apply(w["hermes"], pin) == 0


def steps(res):
    return [s["step"] for s in res["steps"]]


class LookupStub:
    def __init__(self, status="ok"):
        self.calls = []
        self.status = status

    def __call__(self, *a, **k):
        self.calls.append(1)
        return self.status, {"ok": "asked", "skipped": "the lookup is not running here", "warn": "answered HTTP 500"}[self.status]


# ------------------------------------------------------------------------------------------------- the real list

def test_shipped_list_matches_the_pin_and_names_a_recommended_entry():
    lst = json.loads((ROOT / "config" / "hermes-tested.json").read_text())
    pin = json.loads((ROOT / "config" / "hermes-pin.json").read_text())
    ids = [e["id"] for e in lst["entries"]]
    assert lst["recommended"] in ids and len(ids) == len(set(ids))
    for e in lst["entries"]:
        p = json.loads((ROOT / e["pin_file"]).read_text())
        assert p["commit"] == e["commit"] and p["version"] == e["version"] and p["describe"] == e["describe"]
        assert len(e["commit"]) == 40 and e["note"]
    assert lst["entries"][0]["commit"] == pin["commit"]


def test_patch_230_turns_the_dashboard_update_key_off_by_default_with_a_switch():
    pin = json.loads((ROOT / "config" / "hermes-pin.json").read_text())
    e = next(x for x in pin["patches"] if x["file"].startswith("230-"))
    text = (ROOT / "patches" / e["file"]).read_text()
    assert "KREW_UPDATES_MANAGED" in text and '"1"' in text and "'update available' box" in text
    assert e["tests"] == ["tests/hermes_cli/test_dashboard_update_krew_managed.py"]
    assert "230-dashboard-update-krew-managed.patch" in (ROOT / "patches" / "series").read_text().split()


# ------------------------------------------------------------------------------------------------- the check

def test_current_when_on_the_recommended_version(world):
    m, h = world["m"], world["hermes"]
    _git(h, "fetch", "-q", str(world["remote"]), world["B"])
    _git(h, "checkout", "-q", "--detach", world["B"])
    assert m.krew_patch().cmd_apply(h, json.loads((world["kt"] / "config" / "pin-b.json").read_text())) == 0
    r = m.evaluate(h)
    assert r["state"] == "current" and r["level"] == "ok" and r["notice"] is None and r["to"] == "2.0"


def test_update_available_names_from_and_to_and_carries_the_box(world):
    m = world["m"]
    r = m.evaluate(world["hermes"])
    assert r["state"] == "update" and r["from"] == "1.0" and r["to"] == "2.0" and r["level"] == "warn"
    assert r["notice"]["question"] == "Hermes update available: pull update?"
    assert (r["notice"]["yes"], r["notice"]["not_now"]) == ("Yes", "Not now")
    assert "only step that uses the network" in r["notice"]["hover"]


def test_off_the_list_when_the_checkout_was_moved_by_something_else(world):
    m, h = world["m"], world["hermes"]
    (h / "hermes_cli" / "c.py").write_text("y\n")
    _git(h, "add", "-A")
    _git(h, "commit", "-q", "-m", "moved by hand")
    r = m.evaluate(h)
    assert r["state"] == "off-list" and "not on the tested list" in r["headline"]
    assert "pull --yes" in r["what_to_do"] and "put back the tested version" in r["notice"]["question"]


def test_unknown_when_there_is_no_checkout_and_a_broken_list_never_raises(world, tmp_path):
    m = world["m"]
    assert m.evaluate(tmp_path / "nothing")["state"] == "unknown"
    world["lf"].write_text("{not json")
    r = m.evaluate(world["hermes"])
    assert r["state"] == "unknown" and "could not read" in r["headline"]


def test_the_check_makes_no_network_call(world, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert world["m"].evaluate(world["hermes"])["state"] == "update"
    assert world["m"].main(["check", "--hermes", str(world["hermes"])]) == 0


def test_current_reports_the_patches_the_tree_carries(world):
    m, h = world["m"], world["hermes"]
    world["lst"]["recommended"] = "1.0"
    world["lf"].write_text(json.dumps(world["lst"]))
    r = m.evaluate(h)
    assert r["state"] == "unpatched" and r["level"] == "warn" and "0 of 1" in r["patches"]    # NOT "current"
    A_applied(world)
    r = m.evaluate(h)
    assert r["state"] == "current" and r["level"] == "ok" and "1 of 1" in r["patches"]


def test_notice_off_by_env_and_by_file_and_snooze_hides_only_that_target(world, monkeypatch):
    m, h = world["m"], world["hermes"]
    monkeypatch.setenv("KREW_HERMES_UPDATE", "0")
    r = m.evaluate(h)
    assert r["state"] == "update" and r["notice"] is None and r["notice_on"] is False
    monkeypatch.delenv("KREW_HERMES_UPDATE")
    (world["kh"] / "hermes-update-notice.off").write_text("")
    assert m.evaluate(h)["notice"] is None
    (world["kh"] / "hermes-update-notice.off").unlink()
    assert m.evaluate(h)["notice"] is not None
    m.cmd_snooze(1, world["lst"])
    assert m.evaluate(h)["notice"] is None and m.evaluate(h)["state"] == "update"
    assert m.evaluate(h, now=m.time.time() + 3 * 86400)["notice"] is not None          # the snooze ran out
    world["lst"]["entries"].append({"id": "3.0", "version": "3.0", "commit": "c" * 40, "repo": "x", "pin_file": "config/pin-b.json"})
    world["lst"]["recommended"] = "3.0"
    world["lf"].write_text(json.dumps(world["lst"]))
    assert m.evaluate(h)["notice"] is not None                                          # a newer target asks again


def test_cli_check_json_status_file_and_exit_codes(world, capsys):
    m = world["m"]
    assert m.main(["check", "--hermes", str(world["hermes"]), "--json", "--write-status"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "update"
    st = json.loads((world["kh"] / "run-status" / "krew-hermes-update.json").read_text())
    assert st["level"] == "warn" and st["epoch"] > 0 and st["notice"]["question"].endswith("pull update?")
    assert m.main(["check", "--hermes", str(world["hermes"]), "--strict"]) == 2
    assert m.main(["check", "--hermes", str(world["hermes"] / "nope")]) == 0         # never stops a start


def test_no_word_for_crissa_as_a_person_in_the_box():
    m = mod()
    e = json.loads((ROOT / "config" / "hermes-tested.json").read_text())["entries"][0]
    for s in ("update", "off-list"):
        txt = json.dumps(m.box_words(s, "0.21.4", e)).lower()
        assert " she " not in f" {txt} " and " her " not in f" {txt} "


# ------------------------------------------------------------------------------------------------- the pull

def test_pull_without_yes_changes_nothing(world):
    m, h = world["m"], world["hermes"]
    before = _git(h, "rev-parse", "HEAD")
    r = m.pull(h, yes=False, refresh=LookupStub())
    assert r["ok"] and not r["done"] and steps(r) == ["plan"] and _git(h, "rev-parse", "HEAD") == before


def test_pull_happy_path_in_order_with_the_lookup_last(world):
    m, h = world["m"], world["hermes"]
    A_applied(world)
    lookup = LookupStub()
    r = m.pull(h, yes=True, refresh=lookup, patch_tests=lambda d, p: (True, "3 passed"), remote=str(world["remote"]))
    assert r["ok"] and r["done"] and r["note"] == "done", r
    assert steps(r) == ["save", "revert", "stash", "fetch", "checkout", "patches", "test", "restart", "lookup"]
    assert _git(h, "rev-parse", "HEAD") == world["B"]
    assert (h / "hermes_cli" / "a.py").read_text() == "one\nTWO\nthree\nfour\n"        # B's patch on B
    assert (h / "hermes_cli" / "new.py").read_text() == "created by the series\n"
    assert lookup.calls == [1]
    assert "refs/krew/rescue-" in _git(h, "for-each-ref")                                # the old commit is held
    assert m.evaluate(h)["state"] == "current"
    assert json.loads((world["kh"] / "hermes-update-last.json").read_text())["done"] is True


def test_pull_from_off_the_list_saves_the_users_edits_in_a_stash(world):
    m, h = world["m"], world["hermes"]
    (h / "hermes_cli" / "a.py").write_text("my own edit\n")
    r = m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"), remote=str(world["remote"]))
    assert r["done"], r
    s = next(x for x in r["steps"] if x["step"] == "stash")
    assert "1 edited file(s) saved" in s["detail"] and "a.py" in s["detail"]
    assert "my own edit" in _git(h, "stash", "show", "-p", "stash@{0}")


@pytest.mark.parametrize("which", ["fetch", "patches", "test", "restart"])
def test_a_failing_step_puts_the_old_state_back_and_names_the_step(world, which):
    m, h = world["m"], world["hermes"]
    A_applied(world)
    (h / "hermes_cli" / "extra.txt").write_text("untracked stays\n")
    (h / "hermes_cli" / "new.py").write_text("stale leftover of an old stash\n")             # in the way of the series
    before_a = (h / "hermes_cli" / "a.py").read_text()
    kw = dict(refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"), remote=str(world["remote"]))
    if which == "fetch":
        kw["remote"] = str(world["kt"] / "no-such-remote.git")
        h2 = world["hermes"]
    elif which == "patches":
        pin = json.loads((world["kt"] / "config" / "pin-bad.json").read_text())
        (world["kt"] / "config" / "pin-b.json").write_text(json.dumps(pin))
    elif which == "test":
        kw["patch_tests"] = lambda d, p: (False, "1 failed")
    else:
        kw["restart_units"] = ("krew-gateway.service",)
        kw["systemctl"] = lambda *a: subprocess.CompletedProcess(a, 0, "inactive\n" if a[0] == "is-active" else "", "")
    r = m.pull(h, yes=True, **kw)
    assert not r["ok"] and not r["done"] and r["failed_step"] == which, r
    assert steps(r)[-2:] == [which, "rollback"]
    if which in ("test", "restart"):
        assert any(s["step"] == "aside" for s in r["steps"])
    assert _git(h, "rev-parse", "HEAD") == world["A"]
    assert (h / "hermes_cli" / "a.py").read_text() == before_a                           # A's patch is back
    assert m.krew_patch().in_tree(h, json.loads((world["kt"] / "config" / "pin-a.json").read_text()))["missing"] == []
    assert (h / "hermes_cli" / "extra.txt").exists()
    assert (h / "hermes_cli" / "new.py").read_text() == "stale leftover of an old stash\n"   # moved aside, put back
    assert not r["steps"][-1]["detail"].startswith("nothing") or which == "fetch"
    assert not any(s["step"] == "lookup" for s in r["steps"])                            # the docs re-read never ran


def test_a_failed_pull_gives_the_users_edits_back(world):
    m, h = world["m"], world["hermes"]
    (h / "hermes_cli" / "a.py").write_text("my own edit\n")
    r = m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (False, "boom"), remote=str(world["remote"]))
    assert r["failed_step"] == "test" and "your edits back" in r["steps"][-1]["detail"]
    assert (h / "hermes_cli" / "a.py").read_text() == "my own edit\n" and _git(h, "rev-parse", "HEAD") == world["A"]


def test_a_lookup_that_is_down_never_undoes_a_good_update(world):
    m, h = world["m"], world["hermes"]
    r = m.pull(h, yes=True, refresh=LookupStub("skipped"), patch_tests=lambda d, p: (True, "ok"), remote=str(world["remote"]))
    assert r["done"] and r["ok"] and r["note"].startswith("done, lookup not refreshed")
    assert _git(h, "rev-parse", "HEAD") == world["B"]
    assert steps(r)[-1] == "lookup" and r["steps"][-1]["ok"] is False


def test_pull_when_already_on_the_tested_version_does_nothing(world):
    m, h = world["m"], world["hermes"]
    _git(h, "fetch", "-q", str(world["remote"]), world["B"])
    _git(h, "checkout", "-q", "--detach", world["B"])
    assert m.krew_patch().cmd_apply(h, json.loads((world["kt"] / "config" / "pin-b.json").read_text())) == 0
    lookup = LookupStub()
    r = m.pull(h, yes=True, refresh=lookup)
    assert r["done"] and r["note"] == "nothing to do" and lookup.calls == []


def test_a_commit_already_on_the_machine_is_not_fetched(world):
    m, h = world["m"], world["hermes"]
    _git(h, "fetch", "-q", str(world["remote"]), world["B"])                              # present, not checked out
    r = m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"), remote="/no/such/remote")
    assert r["done"] and "no network used" in next(s for s in r["steps"] if s["step"] == "fetch")["detail"]


def test_pull_refuses_a_folder_that_is_not_a_checkout(world, tmp_path):
    r = world["m"].pull(tmp_path / "empty", yes=True, refresh=LookupStub())
    assert not r["ok"] and r["failed_step"] == "save"


# ------------------------------------------------------------------------------------------------- the lookup call

def test_refresh_lookup_posts_the_krew_source_and_skips_when_nothing_listens():
    m = mod()
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    st, line = m.refresh_lookup(f"http://127.0.0.1:{port}/v1/refresh", timeout=5)
    t.join(5)
    srv.server_close()
    assert st == "ok" and seen == {"path": "/v1/refresh", "body": {"source": "krew"}}
    st, line = m.refresh_lookup(f"http://127.0.0.1:{port}/v1/refresh", timeout=2)       # the server is closed now
    assert st == "skipped" and "not running" in line


# ------------------------------------------------------------------------------------------------- the box's wiring

def test_the_panel_tile_carries_the_box_keys_and_the_units_exist():
    spec = importlib.util.spec_from_file_location("kpt_u", ROOT / "panel" / "krew-panel-tiles.py")
    T = importlib.util.module_from_spec(spec)
    import sys
    sys.path.insert(0, str(ROOT / "panel"))
    spec.loader.exec_module(T)
    tile = next(x for x in T.krew_section_tiles("krew services") if x["id"] == "krew-hermes-update")
    assert tile["run"] == {"unit": "krew-hermes-update-pull.service"} and tile["not_now"] == {"unit": "krew-hermes-update-snooze.service"}
    assert tile["status"].endswith("run-status/krew-hermes-update.json") and tile["off"]["file"].endswith("hermes-update-notice.off")
    for n in ("krew-hermes-check.service", "krew-hermes-check.timer", "krew-hermes-update-pull.service",
              "krew-hermes-update-snooze.service"):
        assert (ROOT / "units" / n).is_file(), n
    # a check never fails Krew's start: the unit's ExecStart carries the `-` prefix
    assert "ExecStart=-{python} {krew}/scripts/krew-hermes-update.py check --write-status" in (ROOT / "units" / "krew-hermes-check.service").read_text()
    # `--enable all` starts the check timer (a timer is not opt-in)
    spec2 = importlib.util.spec_from_file_location("kii_u", ROOT / "scripts" / "krew-install.py")
    sys.path.insert(0, str(ROOT / "scripts"))
    I = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(I)
    starts, optin = I.unit_sets()
    assert "krew-hermes-check.timer" in starts and "krew-hermes-check.timer" not in optin


# ------------------------------------------------------------------------------------------------- listed but not patched / newer than recommended

def _on_b(world):
    h = world["hermes"]
    _git(h, "fetch", "-q", str(world["remote"]), world["B"])
    _git(h, "checkout", "-q", "--detach", world["B"])
    return h


def test_a_listed_commit_with_no_patches_is_not_current_and_says_so_in_plain_words(world, monkeypatch):
    m = world["m"]
    h = _on_b(world)
    r = m.evaluate(h)
    assert r["state"] == "unpatched" and r["level"] == "warn"
    assert "on the tested list" in r["headline"] and "patches not fitted" in r["headline"] and "0 of 1" in r["headline"]
    assert "ON THE LIST AND CURRENT" not in r["headline"]
    n = r["notice"]
    assert n and "fit" in n["question"].lower() and "patches" in n["question"].lower() and n["yes"] == "Yes"
    assert "no version change" in n["hover"] and "she" not in n["hover"].lower().split() and "her" not in n["hover"].lower().split()
    # the CLI words and --strict
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = m.main(["check", "--hermes", str(h)])
    assert rc == 0 and "ON THE LIST, PATCHES NOT FITTED" in buf.getvalue() and "ON THE LIST AND CURRENT" not in buf.getvalue()
    with contextlib.redirect_stdout(io.StringIO()):
        assert m.main(["check", "--hermes", str(h), "--strict"]) == 3
    # Not now hides this box too
    m.cmd_snooze(1.0)
    assert m.evaluate(h)["notice"] is None


def test_fit_pull_fits_the_patches_without_a_version_move_or_a_fetch(world):
    m = world["m"]
    h = _on_b(world)
    head = _git(h, "rev-parse", "HEAD")
    r0 = m.pull(h, yes=False)                                       # without --yes it only says what it would do
    assert r0["ok"] and "no version move" in r0["steps"][0]["detail"] and not (h / "hermes_cli" / "new.py").exists()
    r = m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"), remote="/nonexistent/never-used")
    assert r["ok"] and r["done"], r
    assert steps(r) == ["save", "revert", "stash", "fetch", "checkout", "patches", "test", "restart", "lookup"]
    assert "no network used" in [s for s in r["steps"] if s["step"] == "fetch"][0]["detail"]
    assert "no version move" in [s for s in r["steps"] if s["step"] == "checkout"][0]["detail"]
    assert _git(h, "rev-parse", "HEAD") == head
    assert (h / "hermes_cli" / "new.py").exists()
    assert m.evaluate(h)["state"] == "current"


def test_a_failing_fit_puts_the_checkout_back(world):
    m = world["m"]
    h = _on_b(world)
    r = m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (False, "1 failed"))
    assert not r["ok"] and r["failed_step"] == "test"
    assert not (h / "hermes_cli" / "new.py").exists()
    assert m.evaluate(h)["state"] == "unpatched"


def test_a_newer_listed_entry_is_never_offered_a_step_down_as_an_update(world):
    """recommended = the OLDER entry (as in the shipped list today), the checkout is on the NEWER listed one."""
    m = world["m"]
    world["lst"]["recommended"] = "1.0"
    world["lf"].write_text(json.dumps(world["lst"]))
    h = _on_b(world)
    r = m.evaluate(h)
    assert r["state"] == "unpatched" and "update" not in r["headline"].lower() and "-> 1.0" not in r["headline"]
    assert m.pull(h, yes=True, refresh=LookupStub(), patch_tests=lambda d, p: (True, "ok"))["done"]
    r = m.evaluate(h)
    assert r["state"] == "current" and r["ahead"] is True and r["notice"] is None
    assert "newer than the recommended 1.0" in r["headline"] and "no step down" in r["headline"]
    assert "update" not in r["what_to_do"].lower().replace("no step down", "")
    r2 = m.pull(h, yes=True, refresh=LookupStub())                  # and a pull does not move it back
    assert r2["note"] == "nothing to do" and _git(h, "rev-parse", "HEAD") == world["B"]


def test_a_part_fitted_checkout_is_refused_by_the_fit_and_nothing_changes(world):
    m = world["m"]
    h = _on_b(world)
    pdir = world["pdir"]
    (pdir / "15-c.patch").write_text("diff --git a/hermes_cli/b.py b/hermes_cli/b.py\n--- a/hermes_cli/b.py\n"
                                     "+++ b/hermes_cli/b.py\n@@ -1 +1 @@\n-x\n+y\n")
    two = _pin(world["B"], "2.0", pdir, ["10-b.patch", "15-c.patch"])
    (world["kt"] / "config" / "pin-b.json").write_text(json.dumps(two))
    one = dict(two, patches=two["patches"][:1])
    assert m.krew_patch().cmd_apply(h, one) == 0                    # only the first of the two is on it
    r = m.evaluate(h)
    assert r["state"] == "unpatched" and "1 of 2" in r["headline"]
    r = m.pull(h, yes=True, refresh=LookupStub())
    assert not r["ok"] and r["failed_step"] == "save" and "part-fitted" in r["steps"][0]["detail"]
    assert (h / "hermes_cli" / "b.py").read_text() == "x\n"
