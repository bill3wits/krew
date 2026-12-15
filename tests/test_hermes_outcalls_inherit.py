"""Part L5: a profile made after the install is born with the outcalls off (patch 250), under the network guard.

The cheap tests read the series; the live one needs a Hermes checkout that already carries the 1.0 series
(KREW_L5_PATCHED_TREE) and a Python that can run it (KREW_L5_PYTHON), and is skipped without them."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
D1 = ROOT / "patches" / "hermes-1.0"
GUARD = ROOT / "tests" / "outcall_guard"


def test_250_follows_240_in_the_series_and_the_pin_file():
    series = (D1 / "series").read_text(encoding="utf-8").split()
    assert series.index("250-network-outcalls-inherit.patch") == series.index("240-network-outcalls-switch.patch") + 1
    pin = json.loads((ROOT / "config" / "hermes-pin-1.0.json").read_text(encoding="utf-8"))
    assert [e["file"] for e in pin["patches"] if "250-" in e["file"]] == ["hermes-1.0/250-network-outcalls-inherit.patch"]


def test_250_makes_a_profile_follow_the_root_and_the_off_switch_master():
    body = (D1 / "250-network-outcalls-inherit.patch").read_text(encoding="utf-8")
    for needle in ("_root_outcalls_value", "outcalls_allowed(\"https://github.com\")", "config_forbids_downloads",
                   "if own is None:"):
        assert needle in body, needle
    for f in ("hermes_cli/source_check.py", "hermes_cli/default_plugins.py", "hermes_cli/plugins_cadence.py",
              "hermes_cli/venv_sync.py", "agent/proxy_bypass.py"):
        assert f"+++ b/{f}" in body, f


def test_the_guard_does_not_count_a_local_version_probe():
    text = (GUARD / "sitecustomize.py").read_text(encoding="utf-8")
    assert "'--version'" in text and "reaches nothing" in text


TREE = os.environ.get("KREW_L5_PATCHED_TREE", "")
PY = os.environ.get("KREW_L5_PYTHON", "")


@pytest.mark.skipif(not (TREE and PY and Path(TREE, ".git").exists()),
                    reason="set KREW_L5_PATCHED_TREE (a Hermes checkout with the 1.0 series applied) and KREW_L5_PYTHON")
def test_a_profile_made_after_install_makes_no_attempt_under_the_guard(tmp_path):
    root = tmp_path / "home"
    prof = root / "profiles" / "later"
    prof.mkdir(parents=True)
    (root / "config.yaml").write_text("network:\n  outcalls: false\nsecurity:\n  allow_lazy_installs: false\n", encoding="utf-8")
    (prof / "config.yaml").write_text("model:\n  default: ops\n", encoding="utf-8")     # no Krew keys of its own
    log = tmp_path / "guard.log"
    code = (
        "from agent import proxy_bypass as p\n"
        "from hermes_cli import default_plugins, source_check, plugins_cadence\n"
        "import urllib.error, urllib.request\n"
        "assert not p.outcalls_allowed('https://hermes-agent.nousresearch.com/x')\n"
        "assert default_plugins.fetch_policy(__import__('pathlib').Path(%r)) == 'denied'\n"
        "assert source_check.check_for_updates(passive=True).get('reason') == 'disabled'\n"
        "assert plugins_cadence.check_interval_hours() == 0.0\n"
        "from hermes_cli import model_catalog\n"
        "assert model_catalog._fetch_manifest('https://hermes-agent.nousresearch.com/x.json', 2) is None\n"
        "print('ok')\n" % str(prof))
    env = dict(os.environ, HERMES_HOME=str(prof), HOME=str(tmp_path), NETGUARD_LOG=str(log), NETGUARD_ROOT=TREE,
               PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.pathsep.join([str(GUARD), TREE]))
    r = subprocess.run([PY, "-B", "-c", code], cwd=TREE, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "ok" in r.stdout, r.stdout + r.stderr
    entries = [json.loads(l) for l in log.read_text().splitlines() if l.strip()] if log.exists() else []
    assert [e for e in entries if e["kind"] != "LOOP"] == []
