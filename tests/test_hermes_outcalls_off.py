"""Krew's default is NO OUTCALLS: every Hermes reach-out that has a switch is set off in every profile's config,
the one without a switch (models.dev, model lists, PyPI) is covered by the 1.0 series' patch 240, and the README
names each. The live proof (a network guard around the one-shot CLI and a 3-minute gateway) is the part L3 result
page; its guard files are tests/outcall_guard/."""
import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SWITCHES = [("network", "outcalls", False), ("model_catalog", "enabled", False), ("updates", "check", False),
            ("plugins", "auto_update_check_hours", 0), ("security", "allow_lazy_installs", False)]


def _init():
    spec = importlib.util.spec_from_file_location("krew_install_init", ROOT / "scripts" / "krew_install_init.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _get(d, a, b):
    return (d.get(a) or {}).get(b, "MISSING")


def test_template_turns_every_switch_off():
    d = yaml.safe_load((ROOT / "config" / "config.example.yaml").read_text(encoding="utf-8"))
    for a, b, v in SWITCHES:
        assert _get(d, a, b) == v, f"{a}.{b}"


def test_every_profile_config_carries_the_switches():
    m = _init()
    tmpl = (ROOT / "config" / "config.example.yaml").read_text(encoding="utf-8")
    profiles = list(m.kit_profiles()) or ["default"]
    assert profiles
    for p in profiles:
        d = yaml.safe_load(m.profile_config(tmpl, p, "http://127.0.0.1:8000/v1", "ops", "KEY", api_key=False))
        for a, b, v in SWITCHES:
            assert _get(d, a, b) == v, f"{p}: {a}.{b}"


def test_readme_names_each_switch_with_a_reason():
    t = (ROOT / "README.md").read_text(encoding="utf-8")
    sec = t.split("## Outcalls", 1)[1].split("\n## ", 1)[0]
    for a, b, _ in SWITCHES:
        line = [x for x in sec.splitlines() if f"`{a}.{b}" in x]
        assert line and "Turn on" in line[0], f"{a}.{b}"


def test_second_series_carries_the_outcalls_patch_and_the_first_does_not_claim_it():
    series = (ROOT / "patches" / "hermes-1.0" / "series").read_text(encoding="utf-8").split()
    assert "240-network-outcalls-switch.patch" in series
    assert not list((ROOT / "patches").glob("*outcalls*"))   # 0.21.4 has no network.outcalls key (see the part L3 table)
    pin = json.loads((ROOT / "config" / "hermes-pin-1.0.json").read_text(encoding="utf-8"))
    assert any(e["file"].endswith("240-network-outcalls-switch.patch") for e in pin["patches"])


def test_the_patch_leaves_hermes_default_on():
    body = (ROOT / "patches" / "hermes-1.0" / "240-network-outcalls-switch.patch").read_text(encoding="utf-8")
    assert 'default=True) is not False' in body
