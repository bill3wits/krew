"""Part L8 step 1: six Hermes patches are retired because a setting Hermes already has does the same job.

110 (test-only), 160 / 161 (a cosmetic warning). 240 / 250 (outcalls) were retired here first and PUT BACK the same day: the
four native keys + Hermes's managed scope + HERMES_DISABLE_LAZY_INSTALLS stay as a second layer, but a `hermes` started by
hand in a plain shell still phoned out on a stock tree (guard run, part L8 result page). 200 is NOT here: crissa-hands turns its parallel board reads on by default, so the
patch still gives something (the L7 audit read the plugin's own default and missed the hands flag)."""
import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
D1 = ROOT / "patches" / "hermes-1.0"
GONE = ["110-kanban-test-isolation.patch", "160-toolset-cache-custom-names.patch",
        "161-test-plugin-toolset-cache-custom-names.patch"]


def _mod(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_settings_patches_are_out_of_the_series_the_pin_and_the_folder():
    series = (D1 / "series").read_text(encoding="utf-8").split()
    pin = json.loads((ROOT / "config" / "hermes-pin-1.0.json").read_text(encoding="utf-8"))
    files = {Path(e["file"]).name for e in pin["patches"]}
    for g in GONE:
        assert g not in series and g not in files and not (D1 / g).exists(), g
    assert series == sorted(files)


def test_each_is_retired_with_the_reason_and_the_setting_that_replaced_it():
    pin = json.loads((ROOT / "config" / "hermes-pin-1.0.json").read_text(encoding="utf-8"))
    ret = {r["file"]: r for r in pin["retired"]}
    for g in GONE:
        r = ret[g]
        assert len(r["why"]) > 40 and len(r.get("setting", "")) > 10, g


def test_managed_scope_folder_pins_the_four_native_keys(tmp_path):
    o = _mod("krew_outcalls")
    d = o.write_managed(tmp_path / "kh", lambda *_: None)
    cfg = yaml.safe_load((d / "config.yaml").read_text(encoding="utf-8"))
    assert cfg == {"model_catalog": {"enabled": False}, "updates": {"check": False},
                   "plugins": {"auto_update_check_hours": 0}, "security": {"allow_lazy_installs": False}}
    assert o.write_managed(tmp_path / "kh", lambda *_: None) == d           # idempotent


def test_the_environment_a_hermes_process_needs(tmp_path):
    o = _mod("krew_outcalls")
    env = o.outcall_env(tmp_path / "kh")
    assert env == {"HERMES_MANAGED_DIR": str(tmp_path / "kh" / "managed"), "HERMES_DISABLE_LAZY_INSTALLS": "1"}


def test_gateway_dropin_and_session_file_carry_the_environment(tmp_path):
    o = _mod("krew_outcalls")
    units = tmp_path / "cfg" / "systemd" / "user"
    said = []
    wrote = o.write_env_files(tmp_path / "kh", units, said.append)
    drop = (units / "hermes-gateway.service.d" / "krew-outcalls.conf").read_text(encoding="utf-8")
    assert f"Environment=HERMES_MANAGED_DIR={tmp_path / 'kh' / 'managed'}" in drop
    assert "Environment=HERMES_DISABLE_LAZY_INSTALLS=1" in drop
    sess = (tmp_path / "cfg" / "environment.d" / "krew-outcalls.conf").read_text(encoding="utf-8")
    assert "HERMES_DISABLE_LAZY_INSTALLS=1" in sess and "HERMES_MANAGED_DIR=" in sess
    assert len(wrote) == 3 and o.write_env_files(tmp_path / "kh", units, said.append) == wrote   # idempotent


def test_the_templates_carry_only_keys_stock_hermes_reads():
    d = yaml.safe_load((ROOT / "config" / "config.example.yaml").read_text(encoding="utf-8"))
    assert d["network"]["outcalls"] is False           # the master key: Hermes patches 240 / 250 read it
    assert d["updates"]["check"] is False and d["security"]["allow_lazy_installs"] is False


def test_origin_is_parked_on_a_local_address_and_the_real_url_kept(tmp_path):
    import subprocess
    o = _mod("krew_outcalls")
    t = tmp_path / "tree"
    subprocess.run(["git", "init", "-q", str(t)], check=True)
    subprocess.run(["git", "-C", str(t), "remote", "add", "origin", "https://github.com/NousResearch/hermes-agent.git"], check=True)
    said = []
    assert o.park_origin(t, said.append) is True
    get = lambda *a: subprocess.run(["git", "-C", str(t), *a], capture_output=True, text=True).stdout.strip()
    assert get("remote", "get-url", "origin") == o.PARKED_ORIGIN
    assert get("config", "krew.upstream") == "https://github.com/NousResearch/hermes-agent.git"
    assert o.park_origin(t, said.append) is False                      # idempotent
    # a person's own local remote is never touched
    subprocess.run(["git", "-C", str(t), "remote", "set-url", "origin", str(tmp_path / "mine.git")], check=True)
    assert o.park_origin(t, said.append) is False
