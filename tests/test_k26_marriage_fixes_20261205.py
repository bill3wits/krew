"""2026-12-05 (k26): the three faults a dry marriage of krew 1.0.25 against the 1.0.25 kit's own readers found.

1. A Wall is here, so the crew uses HER brain: no engine tiles, no engine stack members (else the Wall's "All OS On" starts
   krew-engine@ops / @crew beside her brain on the one card).
2. The example krew.yaml leaves the gateway and dashboard keys unset, so the installer's real units and ports are written.
3. krew's copy of the Wall's verbs is level with the kit's (names, order, schemas).
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
I = importlib.import_module("krew_install_panel_tiles")
_spec = importlib.util.spec_from_file_location("krew_panel_tiles_k26", ROOT / "panel" / "krew-panel-tiles.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

LOCAL = "http://127.0.0.1:8000/v1 http://127.0.0.1:8005/v1"


class _A:
    link = False
    force = False
    dry_run = False
    hermes_home = ""


def _place(*_a, **_k):
    return None


def _install(tmp_path, monkeypatch, *, wall=True, brains=LOCAL, example_yaml=True, api_port="8792"):
    """What krew-install does for the Control Panel step, against a fake krew home, Hermes home and Wall state home."""
    kh, hh, zh = tmp_path / "kh", tmp_path / "hh", tmp_path / "crissa"
    kh.mkdir()
    hh.mkdir()
    (hh / "krew-topology.env").write_text("KREW_GATEWAY_TOPOLOGY=host\nKREW_GATEWAY_UNIT=hermes-gateway.service\n")
    if api_port:
        (hh / ".env").write_text("API_SERVER_PORT=%s\n" % api_port)
    if example_yaml:
        (kh / "krew.yaml").write_text((ROOT / "config" / "krew.example.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("KREW_HOME", str(kh))
    monkeypatch.setenv("HERMES_HOME", str(hh))
    monkeypatch.delenv("KREW_WALL_REFUSED", raising=False)
    monkeypatch.delenv("KREW_TILES_ENGINES_BY_BRAIN", raising=False)
    monkeypatch.delenv("KREW_JANITOR_SNAPSHOT", raising=False)      # what the janitor tile reads must be the same for both writes of a test:
    monkeypatch.delenv("KREW_JANITOR_CONFIG", raising=False)        # another test file may leave these set in the whole suite (12-06)
    monkeypatch.delenv("KREW_TILES_HOST", raising=False)
    if brains:
        monkeypatch.setenv("KREW_BRAIN_URLS", brains)
    else:
        monkeypatch.delenv("KREW_BRAIN_URLS", raising=False)
    if wall:
        zh.mkdir()
        monkeypatch.setenv("CRISSA_HOME", str(zh))
    else:
        monkeypatch.delenv("CRISSA_HOME", raising=False)
        monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    # the module under test reads krew_settings/krew_hermes from panel/, fresh per test
    a = _A()
    a.hermes_home = str(hh)
    I.install(a, kh, _place, lambda *_: None)
    f = zh / "panel.d" / "krew.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None


# ---- fault 1: her brain, no engines ------------------------------------------------------------------------------------

def test_with_a_wall_here_there_are_no_engine_tiles_and_no_engine_stack_members(tmp_path, monkeypatch):
    m = _install(tmp_path, monkeypatch, wall=True)
    assert m is not None
    ids = [x.get("id") for x in m["tiles"]]
    assert not any(str(i).startswith("krew-engine-") for i in ids), ids
    units = [u for s in m["stack"] for u in s["units"]]
    assert not any(u.startswith("krew-engine@") for u in units), units
    assert [s["id"] for s in m["stack"]] == ["gateway"] and m["stack"][0]["after"] == []


def test_the_gateway_member_keeps_the_real_api_port(tmp_path, monkeypatch):
    m = _install(tmp_path, monkeypatch, wall=True, api_port="8792")
    g = m["stack"][0]
    assert g["health"] == "http://127.0.0.1:8792/health" and g["optional"] is False


def test_a_users_own_engines_setting_still_wins_with_a_wall(tmp_path, monkeypatch):
    kh = tmp_path / "kh"
    cfg = {"engines": {"ops": 8000}}
    assert I.engines_unused(cfg, {"KREW_BRAIN_URLS": LOCAL}, wall=True) == ""


def test_the_kill_switch_still_keeps_them_with_a_wall():
    assert I.engines_unused({}, {"KREW_BRAIN_URLS": LOCAL, "KREW_TILES_ENGINES_BY_BRAIN": "0"}, wall=True) == ""


def test_no_wall_and_local_engines_keep_the_tiles_as_before():
    assert I.engines_unused({}, {"KREW_BRAIN_URLS": LOCAL}, wall=False) == ""


# ---- fault 2: the example leaves the board and gateway keys to the installer ---------------------------------------------

def test_the_example_leaves_the_installers_keys_unset():
    import yaml
    y = yaml.safe_load((ROOT / "config" / "krew.example.yaml").read_text(encoding="utf-8"))
    tiles = ((y.get("panel") or {}).get("tiles")) or {}
    for k in ("gateway", "gateway_port", "gateway_label", "profile_gateways", "dashboard", "dashboard_port", "dashboard_label"):
        assert k not in tiles, k


def test_the_manifests_board_unit_is_one_the_installer_wrote_and_the_ports_agree(tmp_path, monkeypatch):
    m = _install(tmp_path, monkeypatch, wall=True, api_port="8792")
    boards = [x for x in m["tiles"] if str(x.get("unit", "")).endswith("dashboard.service")]
    assert len(boards) == 1
    unit = boards[0]["unit"]
    assert (ROOT / "crew" / "units" / unit).is_file(), unit                       # krew ships and installs this unit
    run = (ROOT / "crew" / "scripts" / "krew-dashboard.py").read_text(encoding="utf-8")
    port = int(re.search(r"^PORT = (\d+)$", run, re.M).group(1))
    assert boards[0]["port"] == port and boards[0]["href"] == "http://127.0.0.1:%d/" % port
    gw = [x for x in m["tiles"] if x.get("unit") == "hermes-gateway.service"]
    assert gw and gw[0]["port"] == 8792                                              # the port marry wrote, not 8642
    assert not any(x.get("match") for x in m["tiles"])                              # one host gateway: no per-profile match


def test_the_marry_step_runs_before_the_panel_step_so_the_gateway_port_is_known():
    src = (ROOT / "scripts" / "krew-install.py").read_text(encoding="utf-8")
    assert src.index("krew_install_marry.marry(a, hh, say)") < src.index("krew_install_panel_tiles.install(a, kh, place, say)")


def test_an_unknown_gateway_port_is_not_the_other_homes_8642(tmp_path, monkeypatch):
    m = _install(tmp_path, monkeypatch, wall=True, api_port="")
    g = [x for x in m["tiles"] if x.get("unit") == "hermes-gateway.service"][0]
    assert g.get("port") != 8642
    assert "health" not in m["stack"][0]


# ---- fault 3: the verbs are level with the kit's ----------------------------------------------------------------------------

EXPECTED_VERBS = ("wall_state", "wall_keys", "wall_cue", "wall_home", "wall_comms", "wall_speak", "wall_ask", "wall_stop", "wall_announce")


def _verbs_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _kit_verbs_file():
    """The kit's source file, from CRISSA_KIT_WALL_VERBS or a checkout beside this one (lib/*_wall_verbs.py); None = not here."""
    env = os.environ.get("CRISSA_KIT_WALL_VERBS", "")
    if env and Path(env).is_file():
        return Path(env)
    found = sorted(ROOT.parent.glob("*/lib/*_wall_verbs.py"))
    return found[0] if found else None


def _krew_verbs():
    pkg = "krew_k26_wall"
    spec = importlib.util.spec_from_file_location(pkg, ROOT / "plugins" / "crissa-wall" / "__init__.py",
                                                  submodule_search_locations=[str(ROOT / "plugins" / "crissa-wall")])
    p = importlib.util.module_from_spec(spec)
    sys.modules[pkg] = p
    spec.loader.exec_module(p)
    return sys.modules[pkg + ".wall_verbs"] if pkg + ".wall_verbs" in sys.modules else p.V


def test_krew_has_every_verb_the_1_0_25_kit_has():
    names = tuple(v[0] for v in _krew_verbs().VERBS)
    assert "wall_announce" in names
    assert names == EXPECTED_VERBS


def test_krew_verbs_match_the_kits_source_when_the_kit_source_is_here():
    f = _kit_verbs_file()
    if f is None:
        pytest.skip("the kit's source tree is not beside this checkout (set CRISSA_KIT_WALL_VERBS to lib/*_wall_verbs.py)")
    src = f.read_text(encoding="utf-8")
    src = src.replace("crissa", "crissa").replace("CRISSA", "CRISSA").replace("Crissa", "Crissa")
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "k26_kit_wall_verbs_copy"
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "kit_wall_verbs.py").write_text(src, encoding="utf-8")
    kit = _verbs_module(tmp / "kit_wall_verbs.py", "k26_kit_wall_verbs")
    ours = _krew_verbs().VERBS
    assert [(v[0], v[1], v[2]) for v in ours] == [(v[0], v[1], v[2]) for v in kit.VERBS]


# ---- follow-on 1: the installer's choices are durable (a later hand-run `krew-panel-tiles write` keeps them) -----------------

def test_a_later_hand_run_write_keeps_the_installers_choices(tmp_path, monkeypatch):
    first = _install(tmp_path, monkeypatch, wall=True, api_port="8792")
    spec = importlib.util.spec_from_file_location("krew_panel_tiles_k26b", ROOT / "panel" / "krew-panel-tiles.py")
    T2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T2)
    r = T2.write()                                  # no cfg: exactly what `krew-panel-tiles.py write` does
    assert r["ok"], r
    again = json.loads(Path(r["written"]).read_text(encoding="utf-8"))
    assert again["tiles"] == first["tiles"] and again["stack"] == first["stack"]
    units = [x.get("unit") for x in again["tiles"]]
    assert "hermes-dashboard.service" not in units and "krew-dashboard.service" in units
    assert [s["id"] for s in again["stack"]] == ["gateway"] and again["stack"][0]["health"].endswith(":8792/health")


def test_krew_yaml_still_outranks_the_record(tmp_path, monkeypatch):
    _install(tmp_path, monkeypatch, wall=True)
    kh = tmp_path / "kh"
    (kh / "krew.yaml").write_text("panel:\n  tiles:\n    dashboard: mine.service\n    dashboard_port: 1234\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("krew_panel_tiles_k26c", ROOT / "panel" / "krew-panel-tiles.py")
    T3 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T3)
    assert T3.settings()["dashboard"] == "mine.service" and T3.settings()["dashboard_port"] == 1234


# ---- found by the live marriage test (real Hermes): the env-pins probe died on a NameError, so `krew init` ended "NOT done" ------

def test_the_env_pins_probe_script_runs_by_itself(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setenv("KREW_HOME", str(tmp_path / "kh"))
    sys.path.insert(0, str(ROOT / "ms" / "lib"))
    sys.path.insert(0, str(ROOT / "crew" / "lib"))
    import hermes_env_pins as P
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "hermes_bootstrap.py").write_text("")
    calls = []

    def runner(argv, **kw):                         # run the real child with the test's own python, then report
        calls.append(argv)
        return subprocess.run([sys.executable] + argv[1:], **kw)

    monkeypatch.setattr(P.KH, "hermes_tree", lambda: tree)
    import types
    fake = types.ModuleType("hermes_runtime")
    fake.home_is_the_install = lambda: True
    fake.runtime_python = lambda: sys.executable
    monkeypatch.setitem(sys.modules, "hermes_runtime", fake)
    out = P.live(["pip"], runner=runner)
    r = subprocess.run([sys.executable] + calls[0][1:], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr                        # the child itself must run (it was a NameError)
    assert "pip" in json.loads(r.stdout.strip().splitlines()[-1])["versions"]      # the key asked is answered (None when pip is not installed: the build's uv venv has none)
    assert "probe:" not in str(out.get("error", ""))
