"""Crissa restarts her own gateway (ported from the house 2026-10-24 e4dd160e8): the marker is written first, the restart is
detached (systemd-run), the startup hook wakes her once and clears the marker. Nothing here restarts anything."""
from __future__ import annotations

import importlib.util
import json

import pytest

from conftest import ROOT


@pytest.fixture(autouse=True)
def _the_front_door_profile_on(monkeypatch):
    """k31: a fresh install no longer creates the front-door profile "crissa"; this file covers what that profile gets
    when it IS created (KREW_INIT_CRISSA_PROFILE=1) or already exists. The retirement itself: test_init_no_crissa_profile_20261224.py."""
    monkeypatch.setenv("KREW_INIT_CRISSA_PROFILE", "1")


def _m(tmp_path, monkeypatch):
    monkeypatch.setenv("KREW_CRISSA_GW_MARKER", str(tmp_path / "m.json"))
    monkeypatch.setenv("KREW_CRISSA_GATEWAY_UNIT", "hermes-gateway.service")
    spec = importlib.util.spec_from_file_location("cgr", ROOT / "crew" / "lib" / "crissa_gw_restart.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_go_writes_the_marker_before_handing_the_restart_to_systemd(tmp_path, monkeypatch):
    m = _m(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "running_now", lambda: "kanban workers running: 0")
    seen = {}

    class P:
        returncode, stdout, stderr = 0, "Running as unit", ""

    def runner(cmd, **kw):
        seen["marker"] = json.loads(m.MARKER.read_text())
        seen["cmd"] = cmd
        return P()
    assert m.go("config change", runner=runner) == 0
    assert seen["marker"]["why"] == "config change" and seen["marker"]["who"] == "crissa"
    assert seen["cmd"][:2] == ["systemd-run", "--user"] and seen["cmd"][-4:] == ["systemctl", "--user", "restart", "hermes-gateway.service"]
    assert seen["cmd"][2].startswith("--unit=crissa-gw-restart-") and "--collect" in seen["cmd"]


def test_the_unit_comes_from_the_topology_not_a_literal(tmp_path, monkeypatch):
    m = _m(tmp_path, monkeypatch)
    monkeypatch.delenv("KREW_CRISSA_GATEWAY_UNIT")
    import hermes_topology as topo
    monkeypatch.setattr(topo, "is_host", lambda: True)
    assert m.unit() == topo.HOST_UNIT
    monkeypatch.setattr(topo, "is_host", lambda: False)
    assert m.unit() == "hermes-crissa-gateway.service"
    monkeypatch.setenv("KREW_CRISSA_GATEWAY_UNIT", "mine.service")
    assert m.unit() == "mine.service"


def test_back_wakes_her_once_and_clears_the_marker(tmp_path, monkeypatch):
    m = _m(tmp_path, monkeypatch)
    m.write_marker("why", now=100.0)
    pages = []
    assert m.back(page_fn=lambda t: pages.append(t) or "ok", up=lambda: True) == 0
    assert len(pages) == 1 and "All set, I'm back, all good" in pages[0] and "(why)" in pages[0]
    assert not m.MARKER.exists()
    assert m.back(page_fn=lambda t: pages.append(t), up=lambda: True) == 0 and len(pages) == 1


def test_no_marker_no_wake(tmp_path, monkeypatch):
    m = _m(tmp_path, monkeypatch)
    assert m.back(page_fn=lambda t: 1 / 0, up=lambda: 1 / 0) == 0


def test_the_hook_fires_on_startup_only_with_a_marker(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("hk", ROOT / "hooks" / "crissa-back" / "handler.py")
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    calls = []
    monkeypatch.setattr(h.subprocess, "Popen", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(h, "MARKER", tmp_path / "none.json")
    monkeypatch.setattr(h, "SCRIPT", ROOT / "crew" / "lib" / "crissa_gw_restart.py")
    h.handle("gateway:startup", {})
    assert calls == []
    (tmp_path / "none.json").write_text("{}")
    h.handle("agent:start", {})
    h.handle("gateway:startup", {})
    assert len(calls) == 1 and calls[0][0][-1] == "back"


def test_the_skill_and_the_soul_carry_the_failsafe():
    assert "crissa_gw_restart.py" in (ROOT / "skills" / "crissa-needs" / "SKILL.md").read_text()
    assert "be sure I come out" in (ROOT / "souls" / "crissa" / "SOUL.md").read_text()


def test_the_installer_places_the_startup_hook_in_the_hermes_home(tmp_path):
    import subprocess
    import sys
    hh, kh = tmp_path / "h", tmp_path / "k"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "krew-install.py"), "--hermes-home", str(hh), "--krew-home", str(kh),
                        "--no-skills", "--only", "krew-board", "--no-marry"], capture_output=True, text=True,
                       env=dict(__import__("os").environ, CRISSA_HOME=str(tmp_path / "z"), CRISSA_PLAYER="http://127.0.0.1:9"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert (hh / "hooks" / "crissa-back" / "HOOK.yaml").is_file() and (hh / "hooks" / "crissa-back" / "handler.py").is_file()


def test_the_installed_crissa_config_lets_her_restart_her_own_gateway_and_nothing_else(tmp_path, monkeypatch):
    """Without the allowlist her failsafe would need an approval, which breaks 'only she knows when, no ask'."""
    import fnmatch
    import sys
    import yaml
    sys.path.insert(0, str(ROOT / "scripts"))
    import krew_install_init as init
    monkeypatch.setenv("KREW_CRISSA_GATEWAY_UNIT", "hermes-gateway.service")
    hh, kh = tmp_path / "h", tmp_path / "k"
    init.write_profiles(hh, "", "", "K", "", lambda *_: None, dry=False, kh=kh)
    cfg = yaml.safe_load((hh / "profiles" / "crissa" / "config.yaml").read_text())
    allow = cfg["command_allowlist"]
    go = "python3 %s/crew/lib/crissa_gw_restart.py go config change" % kh
    restart = "systemd-run --user --unit=crissa-gw-restart-1794 --collect systemctl --user restart hermes-gateway.service"
    assert any(fnmatch.fnmatchcase(go, p) for p in allow) and any(fnmatch.fnmatchcase(restart, p) for p in allow)
    for other in ("systemctl --user restart hermes-gateway.service", "python3 %s/crew/lib/other.py go" % kh,
                  "systemd-run --user --unit=crissa-gw-restart-1 --collect systemctl --user restart krew-board.service"):
        assert not any(fnmatch.fnmatchcase(other, p) for p in allow), other
    for p in ("ada", "lila", "steward"):                  # no other profile gets it
        assert "command_allowlist" not in yaml.safe_load((hh / "profiles" / p / "config.yaml").read_text())


def _init(monkeypatch):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import krew_install_init as init
    monkeypatch.setenv("KREW_CRISSA_GATEWAY_UNIT", "hermes-gateway.service")
    return init


def test_a_kept_crissa_config_takes_the_two_failsafe_entries_and_nothing_of_his_changes(tmp_path, monkeypatch):
    import yaml
    init = _init(monkeypatch)
    hh, kh = tmp_path / "h", tmp_path / "k"
    dst = hh / "profiles" / "crissa" / "config.yaml"
    dst.parent.mkdir(parents=True)
    mine = ("# my own file\nmodel:\n  default: my-model   # keep this\ncommand_allowlist:\n  - \"ls *\"   # mine\n"
            "  - git status\ndisplay:\n  streaming: false\n")
    dst.write_text(mine)
    said = []
    init.write_profiles(hh, "", "", "K", "", said.append, dry=False, kh=kh)
    out = dst.read_text()
    cfg = yaml.safe_load(out)
    assert cfg["command_allowlist"][:2] == ["ls *", "git status"], "his entries stay, in order"
    assert len(cfg["command_allowlist"]) == 4 and any("crissa_gw_restart.py go" in x for x in cfg["command_allowlist"])
    assert "# my own file" in out and "default: my-model   # keep this" in out and "streaming: false" in out and "# mine" in out
    assert cfg["display"] == {"streaming": False} and cfg["model"]["default"] == "my-model"
    backups = list(dst.parent.glob("config.yaml.pre-krew-merge-*"))
    assert len(backups) == 1 and backups[0].read_text() == mine
    assert any("merge" in s and "adds 2" in s for s in said)
    # a second run adds nothing and leaves no second backup
    init.write_profiles(hh, "", "", "K", "", said.append, dry=False, kh=kh)
    assert dst.read_text() == out and len(list(dst.parent.glob("config.yaml.pre-krew-merge-*"))) == 1


def test_a_kept_config_with_no_list_gets_one_and_a_dry_run_changes_nothing(tmp_path, monkeypatch):
    import yaml
    init = _init(monkeypatch)
    hh, kh = tmp_path / "h", tmp_path / "k"
    dst = hh / "profiles" / "crissa" / "config.yaml"
    dst.parent.mkdir(parents=True)
    dst.write_text("model:\n  default: m\n")
    init.write_profiles(hh, "", "", "K", "", lambda *_: None, dry=True, kh=kh)
    assert dst.read_text() == "model:\n  default: m\n" and not list(dst.parent.glob("*.pre-krew-merge-*"))
    init.write_profiles(hh, "", "", "K", "", lambda *_: None, dry=False, kh=kh)
    assert len(yaml.safe_load(dst.read_text())["command_allowlist"]) == 2


def test_an_unusual_allowlist_form_is_left_alone_and_said(tmp_path, monkeypatch):
    init = _init(monkeypatch)
    hh, kh = tmp_path / "h", tmp_path / "k"
    dst = hh / "profiles" / "crissa" / "config.yaml"
    dst.parent.mkdir(parents=True)
    dst.write_text("command_allowlist: [\"ls *\"]\n")
    said = []
    init.write_profiles(hh, "", "", "K", "", said.append, dry=False, kh=kh)
    assert dst.read_text() == "command_allowlist: [\"ls *\"]\n" and any("form krew does not edit" in s for s in said)


def test_the_soul_and_skill_say_anytime_and_that_the_window_only_delivers_krews_request():
    soul = (ROOT / "souls" / "crissa" / "SOUL.md").read_text()
    assert "Gateway restart: yours, anytime, no ask." in soul and "comes from krew (its owed-restart note)" in soul
    skill = (ROOT / "skills" / "crissa-needs" / "SKILL.md").read_text()
    assert "never by waiting for the window" in skill and "restarts you last" not in skill


def test_running_now_finds_the_window_library_in_an_installed_home_and_says_when_it_cannot(tmp_path, monkeypatch):
    """H night 2026-11-09: in ~/.krew/crew/lib the window library was not two levels up, so the restart printed 'unread
    (ModuleNotFoundError)'. It is found under <krew home>/window/lib, and when it is nowhere the line says NOT CHECKED."""
    import shutil
    m = _m(tmp_path, monkeypatch)
    home = tmp_path / "krewhome"
    (home / "window").mkdir(parents=True)
    shutil.copytree(ROOT / "window" / "lib", home / "window" / "lib")
    monkeypatch.setenv("KREW_HOME", str(home))
    monkeypatch.delenv("KREW_WINDOW_LIB", raising=False)
    monkeypatch.setattr(m, "HERE", home / "crew" / "lib")             # an installed layout
    assert m._find_window_lib() == str(home / "window" / "lib")
    monkeypatch.setenv("KREW_HOME", str(tmp_path / "nowhere"))
    monkeypatch.setattr(m, "HERE", tmp_path / "x" / "crew" / "lib")
    monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no hermes")))
    try:
        m._find_window_lib()
        raise AssertionError("should not find it")
    except ModuleNotFoundError:
        pass
    line = m.running_now()
    assert "NOT CHECKED" in line and "unread (ModuleNotFoundError)" not in line
