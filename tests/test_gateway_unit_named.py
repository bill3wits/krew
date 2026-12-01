"""The host gateway's unit is named by the install, not assumed (H step 4, 2026-11-09: the allowlist merge named
hermes-crissa-gateway.service on a box whose one gateway is krew-gateway.service)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "crew" / "lib"))
sys.path.insert(0, str(ROOT / "scripts"))
import hermes_topology as topo  # noqa: E402


def _home(tmp_path, text):
    (tmp_path / "krew-topology.env").write_text(text)
    return tmp_path


def test_the_unit_is_the_one_the_homes_topology_file_names(tmp_path, monkeypatch):
    monkeypatch.delenv("KREW_GATEWAY_UNIT", raising=False)
    monkeypatch.delenv("KREW_GATEWAY_TOPOLOGY", raising=False)
    h = _home(tmp_path, "KREW_GATEWAY_TOPOLOGY=host\nKREW_GATEWAY_UNIT=krew-gateway\n")
    assert topo.topology_at(h) == "host" and topo.resolve_host_unit(h) == "krew-gateway.service"
    host_only = tmp_path / "host-only"
    host_only.mkdir()
    (host_only / "krew-topology.env").write_text("KREW_GATEWAY_TOPOLOGY=host\n")
    assert topo.resolve_host_unit(host_only) == "hermes-gateway.service", "host but unnamed: the reference name"
    plain = tmp_path / "plain"
    plain.mkdir()
    assert topo.resolve_host_unit(plain) == "hermes-gateway.service", "unnamed: the reference name, as before"
    assert topo.topology_at(plain) == "units"


def test_the_process_env_wins_and_a_bare_name_gets_its_suffix(tmp_path, monkeypatch):
    monkeypatch.setenv("KREW_GATEWAY_UNIT", "mine")
    assert topo.resolve_host_unit(tmp_path) == "mine.service"


def test_the_installer_reads_the_home_it_installs_into(tmp_path, monkeypatch):
    import importlib
    monkeypatch.delenv("KREW_GATEWAY_UNIT", raising=False)
    monkeypatch.delenv("KREW_GATEWAY_TOPOLOGY", raising=False)
    monkeypatch.delenv("KREW_CRISSA_GATEWAY_UNIT", raising=False)
    init = importlib.import_module("krew_install_init")
    h = _home(tmp_path, "KREW_GATEWAY_TOPOLOGY=host\nKREW_GATEWAY_UNIT=krew-gateway.service\n")
    assert init._crissa_gateway_unit(h) == "krew-gateway.service"
    units = tmp_path / "u"
    units.mkdir()
    (units / "krew-topology.env").write_text("KREW_GATEWAY_TOPOLOGY=units\n")
    assert init._crissa_gateway_unit(units) == "hermes-crissa-gateway.service"
