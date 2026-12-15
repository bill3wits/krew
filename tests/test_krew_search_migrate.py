"""Unit tests for scripts/krew_search_migrate.py.

Every profile here is a SCRATCH copy shaped like an older 0.21.4 / 1.0.6 install: a config.yaml
whose web block says `search_backend: searxng` and a .env carrying SEARXNG_URL, with no
plugins/web/krew-searxng and no `web/krew-searxng` in plugins.enabled. The step must move those to
`searxng-krew` (with a timestamped .bak, the plugin installed + enabled, the backend flipped) and
leave everything else byte-for-byte alone. Idempotent: a second run changes nothing.

Run one file at a time (steward-map rule). These are pure scratch-home tests: nothing here starts a
server, reaches the network, or touches a real Hermes home.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True

import krew_search_migrate as M      # noqa: E402

K = M.K                                 # krew_install_local, for read_env / profile_homes parity

OLD_CFG = """# house config (scratch, shaped like a 0.21.4 / 1.0.6 install)
model:
  default: ops
web:
  # krew-install --search: web search on this machine's SearXNG; no keyless cloud search
  search_backend: searxng
  keyless_fallback: false
  keyless_rescue: false
plugins:
  enabled:
    - krew-docs
"""

OLD_ENV = "SEARXNG_URL=http://127.0.0.1:8080\nMODEL_KEY=***\n"


def make_profile(home: Path, cfg_text: str | None = OLD_CFG, env_text: str | None = OLD_ENV,
                 *, with_plugin: bool = False) -> Path:
    """A scratch profile home: config.yaml (+ .env) and, optionally, an already-placed plugin."""
    home.mkdir(parents=True, exist_ok=True)
    if cfg_text is not None:
        (home / "config.yaml").write_text(cfg_text, encoding="utf-8")
    if env_text is not None:
        (home / ".env").write_text(env_text, encoding="utf-8")
    if with_plugin:
        src = ROOT / "plugins" / M.SEARCH_PLUGIN
        dst = home / "plugins" / "web" / M.SEARCH_PLUGIN
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.iterdir():
            if f.is_file():
                (dst / f.name).write_bytes(f.read_bytes())
    return home


def say(_line: str) -> None:
    pass


def tree_bytes(home: Path) -> dict[str, bytes]:
    """{relative posix path: bytes} for every file, so 'nothing changed' is a real comparison."""
    out = {}
    for p in sorted(home.rglob("*")):
        if p.is_file():
            out[p.relative_to(home).as_posix()] = p.read_bytes()
    return out


# ---- the core move ----------------------------------------------------------------------------

def test_old_searxng_profile_is_migrated(tmp_path):
    home = make_profile(tmp_path / "steward")
    before_cfg = (home / "config.yaml").read_text(encoding="utf-8")
    before_env = (home / ".env").read_text(encoding="utf-8")

    report = M.migrate_home(home, say)

    assert report["moved"] == ["steward"]
    after = (home / "config.yaml").read_text(encoding="utf-8")
    # backend flipped, and only that key of the web block touched
    assert M.read_search_backend(after) == "searxng-krew"
    assert "keyless_fallback: false" in after and "keyless_rescue: false" in after
    # the rest of the config survived
    assert "model:\n  default: ops" in after and "- krew-docs" in after
    # the plugin is installed and enabled
    installed, enabled = M.plugin_state(home)
    assert installed and enabled
    assert "- web/krew-searxng" in after
    # .env untouched (SEARXNG_URL stays as it was)
    assert (home / ".env").read_text(encoding="utf-8") == before_env
    # a timestamped .bak holds the ORIGINAL config
    baks = list(home.glob("config.yaml.bak-*"))
    assert len(baks) == 1
    assert baks[0].read_text(encoding="utf-8") == before_cfg
    assert before_cfg != after  # the move really changed something


def test_plugin_files_copied_byte_identical(tmp_path):
    home = make_profile(tmp_path / "steward")
    M.migrate_home(home, say)
    src = ROOT / "plugins" / M.SEARCH_PLUGIN
    dst = home / "plugins" / "web" / M.SEARCH_PLUGIN
    for f in src.iterdir():
        if f.is_file() and "__pycache__" not in f.parts:
            assert (dst / f.name).read_bytes() == f.read_bytes(), f.name
    # no .pyc dragged along
    assert not list(dst.rglob("*.pyc"))


def test_idempotent_second_run_changes_nothing(tmp_path):
    home = make_profile(tmp_path / "steward")
    first = M.migrate_home(home, say)
    assert first["moved"] == ["steward"]
    snapshot = tree_bytes(home)
    bak_count = len(list(home.glob("config.yaml.bak-*")))

    second = M.migrate_home(home, say)

    assert second["moved"] == []                      # nothing moved the second time
    assert tree_bytes(home) == snapshot               # byte-for-byte identical home
    assert len(list(home.glob("config.yaml.bak-*"))) == bak_count   # no extra .bak


def test_already_migrated_profile_is_left_alone(tmp_path):
    # searxng-krew + plugin placed + key enabled == the finished state
    cfg = OLD_CFG.replace("search_backend: searxng", "search_backend: searxng-krew")
    cfg = cfg.replace("    - krew-docs", "    - krew-docs\n    - web/krew-searxng")
    home = make_profile(tmp_path / "steward", cfg, with_plugin=True)
    before = tree_bytes(home)

    report = M.migrate_home(home, say)

    assert report["moved"] == []
    assert tree_bytes(home) == before                 # untouched, and no .bak appeared
    assert not list(home.glob("config.yaml.bak-*"))


# ---- edge cases: who is LEFT ALONE -------------------------------------------------------------

def test_no_search_profile_is_untouched(tmp_path):
    cfg = "model:\n  default: ops\nplugins:\n  enabled:\n    - krew-docs\n"   # no web block at all
    home = make_profile(tmp_path / "steward", cfg, env_text="MODEL_KEY=***\n")
    before = tree_bytes(home)

    report = M.migrate_home(home, say)

    assert report["moved"] == []
    assert tree_bytes(home) == before
    assert not (home / "plugins" / "web" / M.SEARCH_PLUGIN).exists()


def test_different_backend_is_untouched_even_with_searxng_url(tmp_path):
    cfg = OLD_CFG.replace("search_backend: searxng", "search_backend: brave")
    home = make_profile(tmp_path / "steward", cfg)          # SEARXNG_URL is still in .env
    before = tree_bytes(home)

    report = M.migrate_home(home, say)

    assert report["moved"] == []
    assert tree_bytes(home) == before                        # the profile chose brave; not ours to move


def test_profile_without_config_yaml_is_skipped(tmp_path):
    home = tmp_path / "steward"
    home.mkdir()
    (home / ".env").write_text(OLD_ENV, encoding="utf-8")    # SEARXNG_URL but no config.yaml
    before = tree_bytes(home)

    report = M.migrate_home(home, say)

    assert report["moved"] == []
    assert tree_bytes(home) == before


# ---- edge cases: the two SEARXNG_URL shapes ----------------------------------------------------

def test_searxng_url_without_web_block_gets_one(tmp_path):
    cfg = "model:\n  default: ops\nplugins:\n  enabled:\n    - krew-docs\n"   # no web block
    home = make_profile(tmp_path / "steward", cfg)

    report = M.migrate_home(home, say)

    assert report["moved"] == ["steward"]
    after = (home / "config.yaml").read_text(encoding="utf-8")
    assert M.read_search_backend(after) == "searxng-krew"     # a minimal web: block was appended
    assert "- web/krew-searxng" in after
    assert M.plugin_state(home) == (True, True)


def test_searxng_krew_backend_with_missing_plugin_is_repaired(tmp_path):
    cfg = OLD_CFG.replace("search_backend: searxng", "search_backend: searxng-krew")  # key not enabled
    home = make_profile(tmp_path / "steward", cfg)            # no plugin dir

    report = M.migrate_home(home, say)

    assert report["moved"] == ["steward"]
    after = (home / "config.yaml").read_text(encoding="utf-8")
    assert M.read_search_backend(after) == "searxng-krew"     # backend kept
    assert "- web/krew-searxng" in after                       # key added
    assert M.plugin_state(home) == (True, True)


# ---- a whole home: only the targets move -------------------------------------------------------

def test_mixed_home_moves_only_the_old_profiles(tmp_path):
    hh = tmp_path / "hermes"
    (hh / "profiles").mkdir(parents=True)
    old = make_profile(hh / "profiles" / "bash")               # default profile's own home is hh itself
    other = make_profile(hh / "profiles" / "lila",
                         OLD_CFG.replace("search_backend: searxng", "search_backend: ddgs"))
    clean = make_profile(hh, cfg_text="model:\n  default: ops\n", env_text=None)  # default home, no search

    report = M.migrate_home(hh, say)

    assert sorted(report["moved"]) == ["bash"]
    assert M.read_search_backend((old / "config.yaml").read_text(encoding="utf-8")) == "searxng-krew"
    assert (other / "config.yaml").read_text(encoding="utf-8") == OLD_CFG.replace(
        "search_backend: searxng", "search_backend: ddgs")     # ddgs profile untouched
    assert not (clean / "plugins" / "web" / M.SEARCH_PLUGIN).exists()


# ---- pure helpers -------------------------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    (OLD_CFG, "searxng"),
    ("web:\n  search_backend: searxng-krew\n", "searxng-krew"),
    ('web:\n  search_backend: "searxng"  # keep\n', "searxng"),
    ("model:\n  default: ops\n", None),                       # no web block
    ("web:\n  keyless_fallback: false\n", None),              # web block, no search_backend
])
def test_read_search_backend(text, want):
    assert M.read_search_backend(text) == want


def test_flip_search_backend_keeps_every_other_line():
    out = M.flip_search_backend(OLD_CFG, "searxng-krew")
    assert "search_backend: searxng-krew" in out
    assert "keyless_fallback: false" in out and "keyless_rescue: false" in out
    assert "model:\n  default: ops" in out and "- krew-docs" in out
    assert M.read_search_backend(out) == "searxng-krew"
    # flipping an already-correct value is a no-op on the text
    assert M.flip_search_backend(out, "searxng-krew") == out


def test_flip_search_backend_appends_a_block_when_there_is_none():
    out = M.flip_search_backend("model:\n  default: ops\n", "searxng-krew")
    assert out.strip().endswith("web:\n  search_backend: searxng-krew")
    assert M.read_search_backend(out) == "searxng-krew"


def test_the_live_hermes_home_is_refused_unless_asked(tmp_path, monkeypatch):
    live = tmp_path / "live-root"
    live.mkdir()
    monkeypatch.setenv("KREW_HERMES_ROOT", str(live))
    with pytest.raises(SystemExit) as e:
        M.migrate_home(live, say)
    assert "live Hermes home" in str(e.value)
    # a profile inside it is the same home
    (live / "profiles").mkdir()
    with pytest.raises(SystemExit):
        M.migrate_home(live / "profiles", say)
    # --really-here lets it through (nothing to move here, but no refusal)
    assert M.migrate_home(live, say, really_here=True)["moved"] == []


def test_a_copy_beside_the_live_home_is_not_refused(tmp_path, monkeypatch):
    live = tmp_path / "live-root"
    live.mkdir()
    monkeypatch.setenv("KREW_HERMES_ROOT", str(live))
    copy = tmp_path / "copy"
    make_profile(copy)
    assert M.migrate_home(copy, say)["moved"] == [copy.name]
