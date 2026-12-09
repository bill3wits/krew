"""krew init on a FRESH Hermes config (12-05 gate): the pin's own defaults already hold a top-level
`plugins:` with only its timeouts (Hermes leaves `enabled` out on purpose). krew appended a second `plugins:` block;
Hermes refused the file as a duplicate key and ran with none of krew's plugins. enable_plugins puts the names under
the one top-level `plugins:` and the file still parses with every key it had."""
import importlib.util
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("krew_install_init", ROOT / "scripts" / "krew_install_init.py")
kii = importlib.util.module_from_spec(spec)
sys.modules["krew_install_init"] = kii
spec.loader.exec_module(kii)

NAMES = ["team-crissa", "krew-board", "hindsight"]

# the shape the pin's Hermes (35272ce28b29, hermes_cli/config_defaults.py "plugins") writes into a fresh config.yaml
FRESH = """model:
  default: qwen
platform_hints: {}
plugins:
  # Deadline (seconds) for one plugin Git clone
  clone_timeout_seconds: 300
  hook_callback_timeout: 30
  load_timeout_seconds: 10
memory:
  provider: none
"""


def _load(text):
    class Strict(yaml.SafeLoader):
        pass

    def no_dupes(loader, node, deep=False):
        keys = [loader.construct_object(k, deep=deep) for k, _ in node.value]
        assert len(keys) == len(set(keys)), "duplicate key: %s" % keys
        return loader.construct_mapping(node, deep)
    Strict.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, no_dupes)
    return yaml.load(text, Loader=Strict)


def test_a_fresh_hermes_config_gets_one_plugins_key_with_the_list_and_keeps_its_timeouts():
    out = kii.enable_plugins(FRESH, NAMES)
    d = _load(out)
    assert d["plugins"]["enabled"] == NAMES
    assert d["plugins"]["clone_timeout_seconds"] == 300 and d["plugins"]["load_timeout_seconds"] == 10
    assert d["memory"] == {"provider": "none"} and out.count("\nplugins:") == 1
    assert "# Deadline (seconds) for one plugin Git clone" in out


def test_an_existing_list_gets_the_names_after_its_items():
    text = "plugins:\n  enabled:\n    - mine\n  clone_timeout_seconds: 300\nother: 1\n"
    d = _load(kii.enable_plugins(text, ["krew-board"]))
    assert d["plugins"]["enabled"] == ["mine", "krew-board"] and d["other"] == 1


def test_a_flow_list_becomes_a_block_list():
    d = _load(kii.enable_plugins("plugins:\n  enabled: [mine]\n  disabled: []\n", ["krew-board"]))
    assert d["plugins"]["enabled"] == ["mine", "krew-board"] and d["plugins"]["disabled"] == []


def test_no_plugins_key_appends_one_block():
    d = _load(kii.enable_plugins("model:\n  default: x\n", NAMES))
    assert d["plugins"] == {"enabled": NAMES}


def test_the_last_key_in_the_file_and_no_names():
    d = _load(kii.enable_plugins("a: 1\nplugins:\n  clone_timeout_seconds: 300", ["x"]))
    assert d["plugins"] == {"enabled": ["x"], "clone_timeout_seconds": 300}
    assert kii.enable_plugins(FRESH, []) == FRESH


def test_plugins_and_gateway_uses_it():
    src = (ROOT / "scripts" / "krew_install_init.py").read_text(encoding="utf-8")
    assert "text = enable_plugins(text, missing)" in src
    assert '"\\nplugins:\\n  enabled:\\n" + "".join' in src.split("def enable_plugins")[1].split("def plugins_and_gateway")[0]
