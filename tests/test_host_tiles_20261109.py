"""2026-11-09: the User saw krew down on the Control Panel's Krew button and the kanban dashboard. The tiles named the default Hermes
home's units (hermes-gateway :8642, hermes-dashboard :9119, a per-profile gateway match, a janitor timer krew never shipped); the host
gateway is krew-gateway.service on its own port and krew had no dashboard unit. The install now tiles what it installed."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
I = importlib.import_module("krew_install_panel_tiles")


def _home(tmp_path, unit="krew-gateway.service", port="8793"):
    hh = tmp_path / "hh"
    hh.mkdir()
    (hh / "krew-topology.env").write_text("KREW_GATEWAY_TOPOLOGY=host\nKREW_GATEWAY_UNIT=%s\n" % unit)
    (hh / ".env").write_text("API_SERVER_PORT=%s\n" % port)
    return hh


def test_tiles_name_the_installed_gateway_dashboard_and_drop_what_does_not_exist(tmp_path):
    cfg = {}
    I.host_tiles(cfg, tmp_path / "kh", _home(tmp_path), lambda *_: None)
    assert cfg["gateway"] == "krew-gateway.service" and cfg["gateway_port"] == 8793
    assert cfg["profile_gateways"] == ""
    assert cfg["dashboard"] == "krew-dashboard.service" and cfg["dashboard_port"] == I.DASHBOARD_PORT
    assert cfg["janitor"] is False          # no krew-janitor.timer in crew/units


def test_a_value_the_user_set_is_kept(tmp_path):
    cfg = {"gateway": "mine.service", "dashboard": "mine-dash.service", "janitor": True}
    I.host_tiles(cfg, tmp_path / "kh", _home(tmp_path), lambda *_: None)
    assert cfg["gateway"] == "mine.service" and cfg["dashboard"] == "mine-dash.service" and cfg["janitor"] is True


def test_the_kill_switch_leaves_the_old_tiles(tmp_path, monkeypatch):
    monkeypatch.setenv("KREW_TILES_HOST", "0")
    cfg = {}
    I.host_tiles(cfg, tmp_path / "kh", _home(tmp_path), lambda *_: None)
    assert cfg == {}


def test_the_dashboard_unit_and_its_tile_share_one_port():
    unit = (ROOT / "crew" / "units" / "krew-dashboard.service").read_text()
    run = (ROOT / "crew" / "scripts" / "krew-dashboard.py").read_text()
    assert "krew-crew-run krew-dashboard.py" in unit and "WantedBy=default.target" in unit and "# krew: opt-in" not in unit
    assert "PORT = %d\n" % I.DASHBOARD_PORT in run
    assert I.DASHBOARD_PORT not in (9119, 8199) and not (8100 <= I.DASHBOARD_PORT < 8300)


def test_the_render_pointer_carries_the_krew_home(tmp_path, monkeypatch):
    import importlib.util
    zh = tmp_path / "crissa"
    zh.mkdir()
    monkeypatch.setenv("CRISSA_HOME", str(zh))
    monkeypatch.delenv("KREW_WALL_REFUSED", raising=False)
    spec = importlib.util.spec_from_file_location("kci_t2", ROOT / "crew" / "scripts" / "krew-crew-install.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.comfy_location = lambda *a, **k: None
    m.render_pointer(tmp_path / "kh", tmp_path / "krewhome" / "crew", tmp_path / "mode", dry=False, say=lambda *_: None)
    assert json.loads((zh / "krew-render.json").read_text())["krew_home"] == str(tmp_path / "krewhome")
