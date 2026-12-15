"""Part L8 step 2b: Hermes patch 50 (a worker keeps the ten-verb kanban kit) is retired. Hermes appends the whole built-in
kanban toolset to every dispatcher-spawned worker and then subtracts `agent.disabled_toolsets`; krew-kanban-lean declares
the toolset `krew_kanban_owner_only` (the board-owner verbs) and each lean worker profile lists it there."""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TREE = os.environ.get("KREW_L8_STOCK_TREE", "")
sys.path.insert(0, str(ROOT / "scripts"))
import krew_install_init as I  # noqa: E402


def _lean():
    spec = importlib.util.spec_from_file_location("krew_kanban_lean_t", ROOT / "plugins" / "krew-kanban-lean" / "__init__.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_two_toolsets_are_the_whole_builtin_kit_and_do_not_overlap():
    m = _lean()
    assert len(m.LEAN) == 10 and len(m.OWNER_ONLY) == 5 and not set(m.LEAN) & set(m.OWNER_ONLY)
    assert m.OWNER_ONLY_TOOLSET == "krew_kanban_owner_only"


def test_every_lean_worker_profile_lists_the_owner_only_toolset_and_the_owner_does_not():
    kit = json.loads((ROOT / "crew" / "config" / "profile-kit.json").read_text(encoding="utf-8"))["profiles"]
    for name, row in kit.items():
        if not isinstance(row, dict):
            continue
        lean = "kanban_lean" in (row.get("toolsets") or [])
        has = "krew_kanban_owner_only" in ((row.get("agent") or {}).get("disabled_toolsets") or [])
        assert lean == has, name
    tmpl = (ROOT / "config" / "config.example.yaml").read_text(encoding="utf-8")
    import yaml
    assert yaml.safe_load(I.profile_config(tmpl, "judge", "", "", "K", api_key=False))["agent"]["disabled_toolsets"] == ["krew_kanban_owner_only"]
    assert "disabled_toolsets" not in yaml.safe_load(I.profile_config(tmpl, "ada", "", "", "K", api_key=False))["agent"]


@pytest.mark.parametrize("before, after", [
    ("model: {}\nagent:\n  max_turns: 8\n", "agent:\n  disabled_toolsets: [krew_kanban_owner_only]\n  max_turns: 8\n"),
    ("agent:\n  disabled_toolsets: [terminal]  # mine\n  max_turns: 8\n", "disabled_toolsets: [terminal, krew_kanban_owner_only]  # mine"),
    ("model: {}\n", "agent:\n  disabled_toolsets: [krew_kanban_owner_only]\n"),
])
def test_a_kept_worker_config_gets_the_entry_and_a_backup(tmp_path, before, after):
    f = tmp_path / "config.yaml"
    f.write_text(before, encoding="utf-8")
    said = []
    row = {"agent": {"disabled_toolsets": ["krew_kanban_owner_only"]}}
    assert I.merge_worker_kit(f, row, said.append, dry=False) is True
    assert after in f.read_text(encoding="utf-8")
    assert list(tmp_path.glob("config.yaml.pre-krew-merge-*"))
    assert I.merge_worker_kit(f, row, said.append, dry=False) is False          # idempotent


def test_a_block_list_in_the_person_own_file_is_left_alone_and_said(tmp_path):
    f = tmp_path / "config.yaml"
    f.write_text("agent:\n  disabled_toolsets:\n    - terminal\n", encoding="utf-8")
    said = []
    assert I.merge_worker_kit(f, {"agent": {"disabled_toolsets": ["krew_kanban_owner_only"]}}, said.append, dry=False) is False
    assert f.read_text(encoding="utf-8") == "agent:\n  disabled_toolsets:\n    - terminal\n" and any("by hand" in s for s in said)


@pytest.mark.skipif(not (TREE and Path(TREE, "tools", "toolsets.py").is_file()), reason="set KREW_L8_STOCK_TREE")
def test_on_a_stock_tree_a_worker_with_the_setting_keeps_exactly_the_lean_kit(monkeypatch):
    import subprocess
    py = os.environ.get("KREW_L5_PYTHON") or sys.executable
    code = r'''
import importlib.util, json, os, sys
os.environ["HERMES_KANBAN_TASK"] = "t_probe"
from tools import toolsets as T
T._is_dispatcher_owned_worker = lambda: True
T._is_delegated_child_context = lambda: False
spec = importlib.util.spec_from_file_location("lean", %r)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.create_custom_toolset = T.create_custom_toolset
import types
sys.modules["toolsets"] = T
import tools.kanban_tools
m.register(types.SimpleNamespace())
kan = lambda names: sorted(n for n in names if n.startswith("kanban_"))
without = kan(T._select_tool_names(["kanban_lean", "file"], None, True))
withit = kan(T._select_tool_names(["kanban_lean", "file"], ["krew_kanban_owner_only"], True))
print("JSON" + json.dumps({"without": without, "with": withit, "lean": sorted(m.LEAN)}))
''' % str(ROOT / "plugins" / "krew-kanban-lean" / "__init__.py")
    env = dict(os.environ, PYTHONPATH=TREE, PYTHONDONTWRITEBYTECODE="1", HERMES_HOME=str(Path(TREE).parent / "k50-home"))
    r = subprocess.run([py, "-B", "-c", code], cwd=TREE, capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr[-3000:]
    got = json.loads(r.stdout.split("JSON", 1)[1])
    assert set(got["without"]) > set(got["lean"]) and got["with"] == got["lean"], (sorted(set(got["with"]) ^ set(got["lean"])), len(got["without"]))
