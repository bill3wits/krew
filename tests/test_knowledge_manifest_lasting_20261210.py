"""k28 A3 item 4: the knowledge entry the installer writes must still point somewhere after the install folder is gone.

It used to name <the checkout>/docs and <the checkout>/skills; a buyer who ran the installer from a temporary folder
had a knowledge entry that died with it. The installer now copies the docs and skills into Krew's own home and points there."""
from __future__ import annotations

import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture
def krew_home(tmp_path, monkeypatch):
    home = tmp_path / "krew-home"
    home.mkdir()
    monkeypatch.setenv("KREW_HOME", str(home))
    monkeypatch.setenv("CRISSA_HOME", str(tmp_path / "no-crissa-home"))
    return home


def test_knowledge_paths_outlive_the_install_folder(tmp_path, krew_home, monkeypatch):
    PT = importlib.import_module("krew_install_panel_tiles")
    fake = tmp_path / "installer-checkout"                # stands in for the folder the installer ran from
    (fake / "docs").mkdir(parents=True)
    (fake / "docs" / "A.md").write_text("# a doc\n", encoding="utf-8")
    (fake / "skills" / "one").mkdir(parents=True)
    (fake / "skills" / "one" / "SKILL.md").write_text("skill\n", encoding="utf-8")
    monkeypatch.setattr(PT, "REPO", fake)
    state = tmp_path / "state"
    (state / "panel.d").mkdir(parents=True)
    f = PT.knowledge(state, krew_home, lambda s: None)
    shutil.rmtree(fake)                                    # the temporary install folder goes
    body = json.loads(f.read_text(encoding="utf-8"))
    for key in ("docs", "skills"):
        p = Path(body["folders"][key])
        assert p.is_dir(), key
        assert krew_home in p.parents and fake not in p.parents
    assert (Path(body["folders"]["docs"]) / "A.md").is_file()
    assert (Path(body["folders"]["skills"]) / "one" / "SKILL.md").is_file()


def test_a_second_install_replaces_the_copy_not_adds_to_it(tmp_path, krew_home, monkeypatch):
    PT = importlib.import_module("krew_install_panel_tiles")
    fake = tmp_path / "c"
    (fake / "docs").mkdir(parents=True)
    (fake / "skills").mkdir()
    (fake / "docs" / "Old.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(PT, "REPO", fake)
    state = tmp_path / "s"
    (state / "panel.d").mkdir(parents=True)
    PT.knowledge(state, krew_home, lambda s: None)
    (fake / "docs" / "Old.md").unlink()
    (fake / "docs" / "New.md").write_text("y", encoding="utf-8")
    f = PT.knowledge(state, krew_home, lambda s: None)
    docs = Path(json.loads(f.read_text(encoding="utf-8"))["folders"]["docs"])
    assert (docs / "New.md").is_file() and not (docs / "Old.md").exists()


def test_the_manifest_names_the_packs_own_hermes_home_when_given(tmp_path):
    PT = importlib.import_module("krew_install_panel_tiles")
    """b28 R4: the kit reads the pack's installed profile configs to say whether Ops is its backup; it finds them here."""
    state, krew_home = tmp_path / "state", tmp_path / "krew"
    (state / "knowledge.d").mkdir(parents=True)
    f = PT.knowledge(state, krew_home, lambda s: None, hermes_home=tmp_path / "hh")
    assert json.loads(f.read_text())["pack_home"] == str(tmp_path / "hh")
    f2 = PT.knowledge(state, krew_home, lambda s: None)
    assert "pack_home" not in json.loads(f2.read_text())
