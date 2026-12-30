"""k31: a fresh Krew install no longer creates the idle front-door profile "crissa" (the owner 2026-12-13: "yes retire it").

Nothing the kit ships needs a Crissa agent inside Hermes: the kit's turns go to the brain endpoint, the board's
orchestrator is Ada. An install that already has the profile keeps it; init never removes one. The switch
KREW_INIT_CRISSA_PROFILE=1 creates it again, as 2.0.0 did."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OTHERS = ("ada", "bash", "steward", "vera", "lila", "scout", "judge")


def _init(**env):
    for k in list(os.environ):
        if k == "KREW_INIT_CRISSA_PROFILE":
            del os.environ[k]
    os.environ.update(env)
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("krewtest_no_crissa_profile", ROOT / "scripts" / "krew_install_init.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_crew_list_has_no_crissa_by_default_and_the_switch_brings_it_back(monkeypatch):
    monkeypatch.delenv("KREW_INIT_CRISSA_PROFILE", raising=False)
    assert _init().CREW == OTHERS
    monkeypatch.setenv("KREW_INIT_CRISSA_PROFILE", "1")
    assert _init(KREW_INIT_CRISSA_PROFILE="1").CREW == ("crissa",) + OTHERS


def test_a_fresh_init_dry_run_names_seven_profiles_and_no_crissa(tmp_path):
    hh, kh = tmp_path / "h", tmp_path / "k"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("KREW_", "HERMES_"))}
    env.update(CRISSA_HOME=str(tmp_path / "no-crissa"), CRISSA_PLAYER="http://127.0.0.1:9", HOME=str(tmp_path))
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "krew-install.py"), "init", "--hermes-home", str(hh),
                        "--krew-home", str(kh), "--endpoint", "http://127.0.0.1:1234/v1", "--model", "m",
                        "--api-key", "not-a-real-key-value", "--no-hermes", "--no-discover", "--yes", "--dry-run"],
                       capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=120)
    assert r.returncode == 0, r.stderr
    for p in OTHERS:
        assert f"profiles/{p}/config.yaml" in r.stdout, p
    assert "profiles/crissa" not in r.stdout and "hermes -p crissa" not in r.stdout


def test_writing_profiles_makes_the_seven_and_keeps_an_existing_crissa_and_its_config(tmp_path, monkeypatch):
    monkeypatch.delenv("KREW_INIT_CRISSA_PROFILE", raising=False)
    init = _init()
    hh, kh = tmp_path / "h", tmp_path / "k"
    mine = hh / "profiles" / "crissa"
    mine.mkdir(parents=True)
    (mine / "config.yaml").write_text("model:\n  default: mine\n", encoding="utf-8")
    init.write_profiles(hh, "https://api.example/v1", "m", "ANTHROPIC_API_KEY", "sk-test-value", lambda *_: None,
                        dry=False, kh=kh)
    for p in OTHERS:
        assert (hh / "profiles" / p / "config.yaml").is_file(), p
    assert (mine / "config.yaml").read_text(encoding="utf-8") == "model:\n  default: mine\n"
    assert (mine / ".env").read_text(encoding="utf-8") == "ANTHROPIC_API_KEY=sk-test-value\n"   # an existing one is kept current (its key), never rewritten
    fresh = tmp_path / "h2"
    init.write_profiles(fresh, "https://api.example/v1", "m", "K", "v", lambda *_: None, dry=False, kh=tmp_path / "k2")
    assert not (fresh / "profiles" / "crissa").exists()
