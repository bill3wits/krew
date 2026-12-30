"""krew-install.py brain show|set (2026-11-08): one endpoint over every profile, backups kept, the restart OWED and never run, show reads back what each profile points at."""
from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import krew_install_brain as B  # noqa: E402
import krew_install_init as init  # noqa: E402

ALL = ("default",) + init._CREW_ALL        # k31: the brain tool also keeps an existing front-door profile current
CFG = "model:\n  provider: custom\n  base_url: %s\n  default: %s\nplatform_toolsets:\n  cli:\n    - terminal\n"


def home(tmp_path, front="http://127.0.0.1:8000/v1|ops", rest="http://127.0.0.1:8005/v1|crew"):
    hh = tmp_path / "hh"
    for p in ALL:
        f = B.config_of(hh, p)
        f.parent.mkdir(parents=True, exist_ok=True)
        u, m = (front if p == "crissa" else rest).split("|")
        f.write_text(CFG % (u, m))
    return hh


def args(**kw):
    d = dict(brains="", endpoint="", model="", key_env="", api_key="", dry_run=False, gateway_unit="krew-gateway.service")
    d.update(kw)
    return types.SimpleNamespace(**d)


def test_set_lays_one_endpoint_over_every_profile_and_owes_the_restart(tmp_path, monkeypatch):
    hh, kh = home(tmp_path), tmp_path / "kh"
    owed, said = [], []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("brain set must never run a command")))
    rc = B.set_brain(hh, kh, args(endpoint="http://127.0.0.1:8005/v1", model="crew"), said.append, owe=lambda u, w, b: owed.append((u, w, b)))
    assert rc == 0
    for p in ALL:
        got = B.read_model(B.config_of(hh, p))
        assert got["base_url"] == "http://127.0.0.1:8005/v1" and got["model"] == "crew", p      # Crissa too: ONE setting
    cr = B.config_of(hh, "crissa")                       # only the file that CHANGED is backed up (the others already pointed there)
    assert cr.with_name("config.yaml.pre-switch-brains").read_text().count("8000") == 1
    assert not B.config_of(hh, "ada").with_name("config.yaml.pre-switch-brains").exists()
    assert owed and owed[0][0] == "krew-gateway.service" and "8005" in owed[0][1]
    assert any("OWED" in s and "nothing restarted" in s for s in said)


def test_set_twice_changes_nothing_and_owes_nothing(tmp_path):
    hh, kh = home(tmp_path, front="http://x/v1|m", rest="http://x/v1|m"), tmp_path / "kh"
    owed = []
    B.set_brain(hh, kh, args(endpoint="http://x/v1", model="m"), lambda s: None, owe=lambda *a: owed.append(a))
    assert owed == []


def test_dry_run_writes_and_owes_nothing(tmp_path):
    hh, kh = home(tmp_path), tmp_path / "kh"
    owed = []
    B.set_brain(hh, kh, args(endpoint="http://y/v1", model="z", dry_run=True), lambda s: None, owe=lambda *a: owed.append(a))
    assert owed == [] and B.read_model(B.config_of(hh, "ada"))["base_url"] == "http://127.0.0.1:8005/v1"


def test_show_reads_back_what_each_profile_points_at_and_what_it_serves(tmp_path):
    hh = home(tmp_path)

    def fake(url, key="", timeout=3.0):
        return (["crew"], "") if ":8005" in url else (None, "connection refused")

    rows = {r["profile"]: r for r in B.show_rows(hh, probe_fn=fake)}
    assert rows["ada"]["status"] == "serving" and rows["default"]["model"] == "crew"
    assert rows["crissa"]["base_url"].endswith(":8000/v1") and rows["crissa"]["status"].startswith("unreachable")
    B.config_of(hh, "judge").write_text(CFG % ("http://127.0.0.1:8005/v1", "other"))
    assert B.show_rows(hh, probe_fn=fake)[ALL.index("judge")]["status"].startswith("model not served (serves crew)")
    assert B.show_rows(tmp_path / "empty", probe_fn=fake)[0]["status"] == "no config"


def test_the_verb_is_wired_into_the_installer():
    t = (ROOT / "scripts" / "krew-install.py").read_text()
    assert 'choices=("init", "brain", "unmarry")' in t and "krew_install_brain.run(a, hh, kh, say)" in t


@pytest.fixture(autouse=True)
def _the_front_door_profile_on(monkeypatch):
    """k31: a fresh install no longer creates the front-door profile "crissa"; this file covers what that profile gets
    when it IS created (KREW_INIT_CRISSA_PROFILE=1) or already exists. The retirement itself: test_init_no_crissa_profile_20261224.py."""
    monkeypatch.setenv("KREW_INIT_CRISSA_PROFILE", "1")


def test_show_lists_the_front_door_profile_only_where_the_home_has_it(tmp_path, monkeypatch):
    """k31: a fresh install has no crissa profile (no row); an upgraded home keeps it current (a row, and the brain set reaches it)."""
    monkeypatch.delenv("KREW_INIT_CRISSA_PROFILE", raising=False)
    fresh = tmp_path / "fresh"
    for p in ("default",) + init.crew_profiles():
        f = B.config_of(fresh, p)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(CFG % ("http://127.0.0.1:8005/v1", "crew"))
    assert "crissa" not in [r["profile"] for r in B.show_rows(fresh, probe_fn=lambda u: (["crew"], ""))]
    old = home(tmp_path)                                  # every profile, the front door too
    assert "crissa" in [r["profile"] for r in B.show_rows(old, probe_fn=lambda u: (["ops", "crew"], ""))]
    kh = tmp_path / "kh"
    B.set_brain(old, kh, args(endpoint="http://127.0.0.1:8005/v1", model="crew"), lambda *_: None, owe=lambda *a: None)
    assert "8005" in B.config_of(old, "crissa").read_text()
