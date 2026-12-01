"""The Render studio finds krew-comfy's recipes through the pointer the crew install writes (11-09: three bare engines)."""
import importlib.util, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(path, name):
    sys.path.insert(0, str(ROOT / "crew" / "lib"))
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def test_pointer_names_recipes(tmp_path, monkeypatch):
    zh = tmp_path / "crissa"; zh.mkdir()
    rec = tmp_path / "r.json"; rec.write_text(json.dumps({"recipes": [{"id": "x1"}]}))
    (zh / "krew-render.json").write_text(json.dumps({"recipes": str(rec)}))
    monkeypatch.setenv("CRISSA_HOME", str(zh)); monkeypatch.delenv("KREW_COMFY_RECIPES", raising=False)
    m = _load(ROOT / "crew" / "lib" / "render_studio.py", "rs_t")
    assert m._recipes_file() == rec
    assert [r["id"] for r in m.catalog_recipes()] == ["x1"]


def test_install_writes_recipes_key(tmp_path, monkeypatch):
    zh = tmp_path / "crissa"; zh.mkdir(); kh = tmp_path / "kh"
    (kh / "plugins" / "krew-comfy").mkdir(parents=True); (kh / "plugins" / "krew-comfy" / "recipes.json").write_text("{}")
    monkeypatch.setenv("CRISSA_HOME", str(zh)); monkeypatch.delenv("KREW_WALL_REFUSED", raising=False)
    m = _load(ROOT / "crew" / "scripts" / "krew-crew-install.py", "kci_t")
    m.comfy_location = lambda *a, **k: None
    m.render_pointer(tmp_path / "krewhome", tmp_path / "crew", tmp_path / "mode", dry=False, say=lambda *_: None, hh=kh)
    assert json.loads((zh / "krew-render.json").read_text())["recipes"] == str(kh / "plugins" / "krew-comfy" / "recipes.json")
