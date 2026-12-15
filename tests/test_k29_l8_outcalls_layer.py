"""Part L8, the SECOND layer under Hermes patches 240 / 250: on a STOCK Hermes tree (no Krew patch) a profile made after the
install makes no outside attempt, under the network guard, when the process has the two environment lines: the managed-scope
folder pins the four keys for every profile, HERMES_DISABLE_LAZY_INSTALLS=1 stops the launch sync, and the checkout's
origin is parked on a local address so Hermes's update lookup (which reads `updates.check` from the profile's OWN file)
stays on the machine. A shell WITHOUT the two lines is not covered on a stock tree (the reason 240 / 250 stay).

The cheap tests read the repo; the live one needs a stock Hermes checkout (KREW_L8_STOCK_TREE) and a Python that can run
it (KREW_L5_PYTHON), and is skipped without them."""
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "tests" / "outcall_guard"


def _mod(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_guard_does_not_count_a_local_version_probe():
    text = (GUARD / "sitecustomize.py").read_text(encoding="utf-8")
    assert "'--version'" in text and "reaches nothing" in text


def test_the_guard_counts_a_git_lookup_of_a_remote_only_when_it_is_not_a_local_path(tmp_path):
    spec = importlib.util.spec_from_file_location("guard_sc", GUARD / "sitecustomize.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    t = tmp_path / "t"
    subprocess.run(["git", "init", "-q", str(t)], check=True)
    git = lambda *a: subprocess.run(["git", "-C", str(t), *a], check=True)
    git("remote", "add", "origin", "https://github.com/NousResearch/hermes-agent.git")
    argv = ["git", "ls-remote", "--exit-code", "--heads", "origin", "refs/heads/main"]
    assert g._local_remote(argv, str(t)) is False                        # GitHub: an outside attempt
    git("remote", "set-url", "origin", _mod("krew_outcalls").PARKED_ORIGIN)
    assert g._local_remote(argv, str(t)) is True                         # parked: stays here
    assert g._local_remote(["git", "ls-remote", "https://github.com/x/y.git"], str(t)) is False
    assert g._local_remote(["git", "fetch", "/some/local/path", "abc"], str(t)) is True


TREE = os.environ.get("KREW_L8_STOCK_TREE", "")
PY = os.environ.get("KREW_L5_PYTHON", "")


@pytest.mark.skipif(not (TREE and PY and Path(TREE, ".git").exists()),
                    reason="set KREW_L8_STOCK_TREE (a stock Hermes checkout at the pin) and KREW_L5_PYTHON")
def test_a_profile_made_after_install_makes_no_attempt_under_the_guard(tmp_path):
    o = _mod("krew_outcalls")
    tree = tmp_path / "tree"
    subprocess.run(["git", "clone", "-q", "--shared", TREE, str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "remote", "set-url", "origin", "https://github.com/NousResearch/hermes-agent.git"], check=True)
    assert o.park_origin(tree, lambda *_: None)
    kh = tmp_path / "krew"
    managed = o.write_managed(kh, lambda *_: None)
    root = tmp_path / "home"
    prof = root / "profiles" / "later"
    prof.mkdir(parents=True)
    (root / "config.yaml").write_text("model:\n  default: ops\n", encoding="utf-8")
    (prof / "config.yaml").write_text("model:\n  default: ops\n", encoding="utf-8")     # none of the keys of its own
    log = tmp_path / "guard.log"
    code = (
        "import pathlib\n"
        "from hermes_cli import default_plugins, source_check, plugins_cadence, model_catalog\n"
        "assert default_plugins.fetch_policy(pathlib.Path(%r)) == 'denied'\n"
        "source_check.check_for_updates(passive=True)\n"
        "assert plugins_cadence.check_interval_hours() == 0.0\n"
        "model_catalog.get_catalog(force_refresh=True)\n"
        "print('ok')\n" % str(prof))
    env = dict(os.environ, HERMES_HOME=str(prof), HOME=str(tmp_path), NETGUARD_LOG=str(log), NETGUARD_ROOT=str(tree),
               PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.pathsep.join([str(GUARD), str(tree)]), **o.outcall_env(kh))
    r = subprocess.run([PY, "-B", "-c", code], cwd=str(tree), env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and "ok" in r.stdout, r.stdout + r.stderr
    entries = [json.loads(l) for l in log.read_text().splitlines() if l.strip()] if log.exists() else []
    assert [e for e in entries if e["kind"] != "LOOP"] == []
    assert managed.is_dir()


def test_the_managed_scope_folder_pins_exactly_the_four_native_switches():
    m = _mod("krew_outcalls")
    want = {("model_catalog", "enabled"): False, ("updates", "check"): False,
            ("plugins", "auto_update_check_hours"): 0, ("security", "allow_lazy_installs"): False}
    for (a, b), v in want.items():
        assert m.MANAGED[a][b] == v, f"{a}.{b}"
    assert sum(len(x) for x in m.MANAGED.values()) == len(want)
