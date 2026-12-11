"""k28 A3 item 5: the daily report's disk row no longer reads a literal /data (a buyer's box has none)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "crew" / "lib"))
sys.path.insert(0, str(ROOT / "window" / "lib"))
import krew_daily as hd  # noqa: E402


def test_default_mount_is_krews_own_home_not_a_literal_data(tmp_path, monkeypatch):
    monkeypatch.delenv("KREW_DATA_MOUNT", raising=False)
    monkeypatch.setenv("KREW_HOME", str(tmp_path / "kh"))
    (tmp_path / "kh").mkdir()
    assert hd._data_mount() == tmp_path / "kh"
    assert 'Path("/data")' not in (ROOT / "crew" / "lib" / "krew_daily.py").read_text(encoding="utf-8")


def test_an_env_given_path_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("KREW_DATA_MOUNT", str(tmp_path))
    assert hd._data_mount() == tmp_path


def test_a_missing_folder_falls_back_to_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("KREW_DATA_MOUNT", str(tmp_path / "nope"))
    assert hd._data_mount() == Path.home()
