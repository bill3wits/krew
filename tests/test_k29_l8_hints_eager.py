"""Part L8 step 3: Hermes patches 120 (no AGENTS.md hints in a tool result) and 130 (tools.tool_search.eager) become small
wrappers in Krew's own plugins (krew-hands, krew-board / krew-docs). Unit cases with stand-in modules always run; the
`stock` cases run the same code against a stock Hermes checkout (KREW_L8_STOCK_TREE + KREW_L5_PYTHON)."""
import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TREE = os.environ.get("KREW_L8_STOCK_TREE", "")
PY = os.environ.get("KREW_L5_PYTHON") or sys.executable
stock = pytest.mark.skipif(not (TREE and Path(TREE, "tools", "deferral.py").is_file()), reason="set KREW_L8_STOCK_TREE")


def _file(rel, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel, submodule_search_locations=None)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


S = _file("plugins/krew-board/krew_settings.py", "ks_t")


def test_keep_eager_tools_answers_no_for_the_named_tools_and_asks_hermes_for_the_rest(monkeypatch):
    fake = types.ModuleType("tools.deferral")
    fake.is_deferrable_tool_name = lambda name, defer_tools=None: True
    monkeypatch.setitem(sys.modules, "tools", types.ModuleType("tools"))
    monkeypatch.setitem(sys.modules, "tools.deferral", fake)
    monkeypatch.setattr(S, "eager_names", lambda: frozenset({"team_board"}))
    assert S.keep_eager_tools() is True and S.keep_eager_tools() is True        # idempotent: one wrapper
    assert fake.is_deferrable_tool_name("team_board") is False and fake.is_deferrable_tool_name("other") is True
    assert fake.is_deferrable_tool_name._krew_eager is True


def test_without_tool_search_nothing_is_wrapped(monkeypatch):
    monkeypatch.setitem(sys.modules, "tools", types.ModuleType("tools"))
    monkeypatch.setitem(sys.modules, "tools.deferral", None)         # an import that fails
    assert S.keep_eager_tools() is False


def test_the_two_plugins_that_own_the_eager_tools_call_it():
    for rel in ("plugins/krew-board/__init__.py", "plugins/krew-docs/__init__.py"):
        assert "S.keep_eager_tools()" in (ROOT / rel).read_text(encoding="utf-8"), rel


def test_krew_hands_quiets_the_tracker_only_when_asked(monkeypatch):
    mod = types.ModuleType("agent.subdirectory_hints")

    class T:
        def check_tool_call(self, n, a):
            return "HINT"
    mod.SubdirectoryHintTracker = T
    monkeypatch.setitem(sys.modules, "agent", types.ModuleType("agent"))
    monkeypatch.setitem(sys.modules, "agent.subdirectory_hints", mod)
    sys.path.insert(0, str(ROOT / "plugins"))
    spec = importlib.util.spec_from_file_location("krew_hands_t", ROOT / "plugins" / "krew-hands" / "__init__.py",
                                                  submodule_search_locations=[str(ROOT / "plugins" / "krew-hands")])
    pkg = importlib.util.module_from_spec(spec)
    sys.modules["krew_hands_t"] = pkg
    spec.loader.exec_module(pkg)
    H = importlib.import_module("krew_hands_t.hands")
    monkeypatch.delenv("HERMES_SUBDIRECTORY_HINTS", raising=False)
    assert H.quiet_subdirectory_hints() is False and T().check_tool_call("read_file", {}) == "HINT"
    monkeypatch.setenv("HERMES_SUBDIRECTORY_HINTS", "0")
    assert H.quiet_subdirectory_hints() is True and T().check_tool_call("read_file", {}) is None


def _run_stock(code, tmp_path, config=""):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "config.yaml").write_text(config, encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=TREE, PYTHONDONTWRITEBYTECODE="1", HERMES_HOME=str(home), HOME=str(tmp_path))
    r = subprocess.run([PY, "-B", "-c", code], cwd=TREE, capture_output=True, text=True, env=env, timeout=180)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.split("JSON", 1)[1])


@stock
def test_stock_tree_the_eager_tool_stays_in_the_array_and_a_plugin_tool_beside_it_still_defers(tmp_path):
    code = r'''
import importlib.util, json
spec = importlib.util.spec_from_file_location("ks", %r); ks = importlib.util.module_from_spec(spec); spec.loader.exec_module(ks)
from tools.registry import registry
import tools.deferral as D
for n in ("team_board", "team_other"):
    registry.register(name=n, toolset="team", schema={"name": n, "description": "d", "parameters": {"type": "object", "properties": {}}},
                      handler=lambda *a, **k: "x")
before = {n: D.is_deferrable_tool_name(n) for n in ("team_board", "team_other")}
ks.keep_eager_tools()
after = {n: D.is_deferrable_tool_name(n) for n in ("team_board", "team_other")}
print("JSON" + json.dumps({"before": before, "after": after}))
''' % str(ROOT / "plugins" / "krew-board" / "krew_settings.py")
    got = _run_stock(code, tmp_path, "tools:\n  tool_search:\n    eager: [team_board]\n")
    assert got["before"] == {"team_board": True, "team_other": True}
    assert got["after"] == {"team_board": False, "team_other": True}


@stock
def test_stock_tree_a_file_read_in_a_subfolder_with_an_agents_file_adds_nothing_once_quiet(tmp_path):
    proj = tmp_path / "proj"
    (proj / "sub").mkdir(parents=True)
    (proj / "sub" / "AGENTS.md").write_text("# rules for sub\nDo the thing.\n", encoding="utf-8")
    (proj / "sub" / "a.py").write_text("x = 1\n", encoding="utf-8")
    code = r'''
import importlib.util, json, os, sys, types
from agent.subdirectory_hints import SubdirectoryHintTracker as T
args = {"path": %r}
loud = T(working_dir=%r).check_tool_call("read_file", args)
sys.path.insert(0, %r)
spec = importlib.util.spec_from_file_location("kh", %r, submodule_search_locations=[%r]); kh = importlib.util.module_from_spec(spec)
sys.modules["kh"] = kh; spec.loader.exec_module(kh)
import importlib; H = importlib.import_module("kh.hands")
os.environ["HERMES_SUBDIRECTORY_HINTS"] = "0"
assert H.quiet_subdirectory_hints()
quiet = T(working_dir=%r).check_tool_call("read_file", args)
print("JSON" + json.dumps({"loud": loud, "quiet": quiet}))
''' % (str(proj / "sub" / "a.py"), str(proj), str(ROOT / "plugins"), str(ROOT / "plugins" / "krew-hands" / "__init__.py"),
       str(ROOT / "plugins" / "krew-hands"), str(proj))
    got = _run_stock(code, tmp_path)
    assert got["loud"] and "rules for sub" in got["loud"]
    assert got["quiet"] is None
