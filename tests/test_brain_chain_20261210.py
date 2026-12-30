"""b28 R1 / R2 / R3: a profile on the crew brain carries a real fallback chain (Ops through the forwarder, then Ops
direct, api_max_retries 1); the front door is on Ops direct with no chain; an old kept config takes the chain without
losing anything else; the engine script refuses a Crew start with no model chosen. No server, no unit, no network."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest
import yaml

from conftest import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "crew" / "scripts"))
import importlib.util  # noqa: E402

import krew_install_init as init  # noqa: E402

FWD = "http://127.0.0.1:8001/v1"
OPS = "http://127.0.0.1:8000/v1"
CREW = "http://127.0.0.1:8005/v1"


def _write(tmp_path, brains, docker=False):
    hh, kh = tmp_path / "h", tmp_path / "k"
    init.write_profiles(hh, brains["crew"]["base_url"], brains["crew"]["model"], "KREW_MODEL_API_KEY", "", lambda *_: None,
                        dry=False, brains=brains, docker=docker, kh=kh)
    return hh, kh


def _cfg(p):
    return yaml.safe_load(p.read_text())


def test_a_working_profile_carries_exactly_the_chain(tmp_path):
    hh, _ = _write(tmp_path, init.resolve_brains("engines"))
    for p in ("ada", "bash", "steward", "vera", "lila", "scout", "judge"):
        c = _cfg(hh / "profiles" / p / "config.yaml")
        assert c["model"]["base_url"] == CREW and c["model"]["default"] == "crew", p
        assert c["fallback_model"] == [
            {"provider": "custom", "model": "ops", "base_url": FWD},
            {"provider": "custom", "model": "ops", "base_url": OPS}], p
        assert c["agent"]["api_max_retries"] == 1, p
    b = _cfg(hh / "profiles" / "bash" / "config.yaml")
    assert b["agent"]["max_turns"] == 80, "the profile's own agent settings are kept"
    d = _cfg(hh / "config.yaml")
    assert d["fallback_model"][1]["base_url"] == OPS and d["agent"]["api_max_retries"] == 1


def test_the_front_door_is_ops_direct_with_no_forwarder_and_no_crew(tmp_path):
    hh, _ = _write(tmp_path, init.resolve_brains("engines"))
    c = _cfg(hh / "profiles" / "crissa" / "config.yaml")
    assert c["model"]["base_url"] == OPS and c["model"]["default"] == "ops"
    assert "fallback_model" not in c
    assert "8001" not in (hh / "profiles" / "crissa" / "config.yaml").read_text()
    assert "api_max_retries" not in c.get("agent", {})


@pytest.mark.parametrize("preset", ["xai", "claude"])
def test_one_endpoint_for_both_brains_writes_no_chain(tmp_path, preset):
    hh, _ = _write(tmp_path, init.resolve_brains(preset))
    for f in hh.rglob("config.yaml"):
        assert "fallback_model" not in f.read_text(), f
    c = init.resolve_brains("engines", "http://127.0.0.1:9/v1")
    assert init.brain_chain(c) == []


def test_the_ports_come_from_the_presets_file_only():
    import json
    pre = json.loads((ROOT / "crew" / "config" / "brain-presets.json").read_text())["presets"]["engines"]
    assert pre["ops"]["forwarder_base_url"] == FWD
    src = (ROOT / "scripts" / "krew_install_init.py").read_text()
    assert "8001" not in src and "base_url=http://" not in src


def test_the_pin_check_accepts_the_written_chain(tmp_path):
    hh, _ = _write(tmp_path, init.resolve_brains("engines"))
    spec = importlib.util.spec_from_file_location("krew_pin_check", ROOT / "crew" / "scripts" / "krew-pin-check.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.check_fallbacks(root_config=hh / "config.yaml", profiles=hh / "profiles") == []


OLD = """model:
  provider: custom
  base_url: http://127.0.0.1:8005/v1
  default: crew
agent:
  max_turns: 33   # mine
display:
  skin: mine
"""


def test_a_kept_old_profile_takes_the_chain_and_loses_nothing(tmp_path):
    hh, kh = tmp_path / "h", tmp_path / "k"
    cfg = hh / "profiles" / "bash" / "config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(OLD)
    pack = kh / "packs" / "distributions" / "bash" / "config.yaml"
    pack.parent.mkdir(parents=True)
    pack.write_text(OLD)
    brains = init.resolve_brains("engines")
    init.write_profiles(hh, CREW, "crew", "K", "", lambda *_: None, dry=False, brains=brains, docker=False, kh=kh)
    for f in (cfg, pack):
        t = f.read_text()
        c = yaml.safe_load(t)
        assert c["agent"]["max_turns"] == 33 and c["agent"]["api_max_retries"] == 1
        assert c["display"] == {"skin": "mine"} and "# mine" in t
        assert [e["base_url"] for e in c["fallback_model"]] == [FWD, OPS]
    assert list(cfg.parent.glob("config.yaml.pre-krew-chain-*")), "a backup is kept"
    before = cfg.read_text()
    init.write_profiles(hh, CREW, "crew", "K", "", lambda *_: None, dry=False, brains=brains, docker=False, kh=kh)
    assert cfg.read_text() == before, "a second install changes nothing"


def test_a_persons_own_fallback_retries_and_endpoint_are_theirs(tmp_path):
    brains = init.resolve_brains("engines")
    mine = OLD.replace("max_turns: 33   # mine", "api_max_retries: 5") + "fallback_model:\n  provider: custom\n  model: x\n  base_url: http://h/v1\n"
    out = init.add_chain(mine, init.brain_chain(brains))
    assert out == mine
    hh = tmp_path / "h"
    cfg = hh / "profiles" / "bash" / "config.yaml"
    cfg.parent.mkdir(parents=True)
    other = OLD.replace(CREW, "http://other-host.example:1234/v1")
    cfg.write_text(other)
    init.write_profiles(hh, CREW, "crew", "K", "", lambda *_: None, dry=False, brains=brains, docker=False)
    # their endpoint and file stay theirs; the one line a worker's lean kit now needs (part L8, patch 50 retired) is merged in
    assert cfg.read_text() == other.replace("agent:\n", "agent:\n  disabled_toolsets: [krew_kanban_owner_only]\n", 1)


def test_an_old_front_door_on_crew_goes_to_ops(tmp_path):
    """The cause of 'crissa on crew' in an old install: a kept config is never rewritten, so a profile made before the
    presets existed stayed on the crew brain. The same rule as a fresh install now, only while its line is exactly the
    installer's own crew brain."""
    hh = tmp_path / "h"
    cfg = hh / "profiles" / "crissa" / "config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(OLD)
    init.write_profiles(hh, CREW, "crew", "K", "", lambda *_: None, dry=False, brains=init.resolve_brains("engines"), docker=False)
    c = _cfg(cfg)
    assert c["model"]["base_url"] == OPS and c["model"]["default"] == "ops" and "fallback_model" not in c
    assert c["agent"]["max_turns"] == 33 and c["display"] == {"skin": "mine"}


def test_dry_run_changes_no_file(tmp_path):
    hh = tmp_path / "h"
    cfg = hh / "profiles" / "bash" / "config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(OLD)
    init.write_profiles(hh, CREW, "crew", "K", "", lambda *_: None, dry=True, brains=init.resolve_brains("engines"), docker=False)
    assert cfg.read_text() == OLD and not list(cfg.parent.glob("*.pre-krew-chain-*"))


def _engine(tmp_path, env_extra, name="crew"):
    home = tmp_path / "krew"
    home.mkdir(exist_ok=True)
    env = {"HOME": str(tmp_path), "KREW_HOME": str(home), "PATH": "/usr/bin:/bin", "KREW_ENGINE_DRY": "1",
           "HF_HOME": str(tmp_path / "hf")}
    env.update(env_extra)
    return subprocess.run(["bash", str(ROOT / "engines" / "start-engine.sh"), name], capture_output=True, text=True, env=env)


def test_crew_with_no_model_chosen_refuses_in_one_sentence(tmp_path):
    (tmp_path / "krew").mkdir()
    (tmp_path / "krew" / "engines.env").write_text("CREW_KV_BYTES=1000\n")
    r = _engine(tmp_path, {})
    assert r.returncode == 2
    assert r.stderr.strip() == "Crew has no model chosen. Pick one on the Control Panel's Core tab."


def test_crew_with_a_model_goes_on_and_no_machine_path_is_the_default(tmp_path):
    (tmp_path / "krew").mkdir()
    (tmp_path / "krew" / "engines.env").write_text("CREW_KV_BYTES=1000\n")
    r = _engine(tmp_path, {"CREW_MODEL": str(tmp_path / "m")})
    assert r.returncode == 0 and str(tmp_path / "m") in r.stdout
    assert "CREW_MODEL" in (ROOT / "engines" / "start-engine.sh").read_text()


@pytest.fixture(autouse=True)
def _the_front_door_profile_on(monkeypatch):
    """k31: a fresh install no longer creates the front-door profile "crissa"; this file covers what that profile gets
    when it IS created (KREW_INIT_CRISSA_PROFILE=1) or already exists. The retirement itself: test_init_no_crissa_profile_20261224.py."""
    monkeypatch.setenv("KREW_INIT_CRISSA_PROFILE", "1")
