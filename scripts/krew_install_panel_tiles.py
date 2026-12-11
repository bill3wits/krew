"""krew-install's Control Panel step (called from scripts/krew-install.py): krew's tiles in the Crissa panel.

Crissa owns the one Control Panel (in the Wall); krew only adds its few tiles to the panel's bottom section (the
owner 2026-10-06). This places panel/ (krew-panel-tiles.py + its krew_settings.py copy) under $KREW_HOME/panel and
writes the add-on manifest where the panel looks (panel.tiles.dir, else $CRISSA_HOME/panel.d, else ~/.crissa/panel.d
when Crissa is installed). With no panel found it writes nothing and says how to add the tiles later. Nothing is
restarted: the panel reads its add-on folder on its own next look.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _tiles_module():
    spec = importlib.util.spec_from_file_location("krew_panel_tiles", REPO / "panel" / "krew-panel-tiles.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# THE ENGINE TILES ONLY WHEN AN ENGINE IS THE BRAIN (crissatest 2026-10-31, the User: "krew came up not the models
# though"): on the claude brain the Control Panel listed krew-engine@ops / @crew, never installed or used, as down.
# krew init passes the brains' URLs (KREW_BRAIN_URLS); when none of them is this machine's, the engines are not
# tiled. A panel.tiles.engines the user set is kept. Kill: KREW_TILES_ENGINES_BY_BRAIN=0.
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]", "0.0.0.0")


def engines_unused(cfg: dict, env=None, wall: bool = False) -> str:
    """'' = tile the engines as before; else why not. `wall`: a Crissa Wall is here (k26, 2026-12-05): the crew uses HER brain
    (the owner's ruling: a second brain beside her is never started), so krew's own engines get no tiles and, since the stack
    members are built from the same table, no stack member either: the Wall's "All OS On" would start krew-engine@ops / @crew
    beside hers on the one card. Beside a Wall, engines you want tiled are named in krew.yaml panel.tiles.engines."""
    env = os.environ if env is None else env
    if str(env.get("KREW_TILES_ENGINES_BY_BRAIN", "1")).strip().lower() in ("0", "false", "no", "off"):
        return ""
    if "engines" in cfg:
        return ""
    if wall:
        return "a Wall is here and the crew uses its brain (no second brain beside her)"
    urls = str(env.get("KREW_BRAIN_URLS") or "").split()
    if not urls:
        return ""
    if any(h in u for u in urls for h in LOCAL_HOSTS):
        return ""
    return "the brains are " + ", ".join(sorted(set(urls))) + " (no engine on this machine)"


def _hermes_home() -> Path:
    spec = importlib.util.spec_from_file_location("krew_hermes_h", REPO / "crew" / "lib" / "krew_hermes.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.hermes_home()


DASHBOARD_PORT = 9129          # krew's own dashboard (crew/units/krew-dashboard.service): NOT 9119, which is the default Hermes home's


def _env_port(hh: Path) -> int | None:
    """API_SERVER_PORT of the host gateway: the home's .env, else the crissa profile's."""
    for f in (hh / ".env", hh / "profiles" / "crissa" / ".env"):
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.startswith("API_SERVER_PORT="):
                    return int(line.split("=", 1)[1].strip().strip("\"'"))
        except (OSError, ValueError):
            continue
    return None


def host_tiles(cfg: dict, kh: Path, hh: Path, say) -> None:
    """The tiles name THIS krew's units, not the default Hermes home's (11-09, the User saw krew down on the Control Panel): the
    gateway is the unit the install named (krew-topology.env / KREW_GATEWAY_UNIT) on the port its API server holds, the dashboard is
    krew-dashboard.service, a per-profile gateway match is dropped under the host topology (one gateway serves every profile), and the
    janitor tile only when a janitor unit is installed. A value the user set in krew.yaml `panel.tiles` is kept. Kill KREW_TILES_HOST=0."""
    if str(os.environ.get("KREW_TILES_HOST", "1")).strip().lower() in ("0", "false", "no", "off"):
        return
    try:        # loaded by path: crew/lib is not on this script's import path
        spec = importlib.util.spec_from_file_location("krew_hermes_topology", REPO / "crew" / "lib" / "hermes_topology.py")
        topo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(topo)
        unit = topo.resolve_host_unit(hh)
    except Exception:  # noqa: BLE001
        return
    if unit and "gateway" not in cfg:
        cfg["gateway"] = unit
        port = _env_port(hh)
        # the port marry chose, else none: never the default Hermes home's 8642 (nothing of krew's answers there)
        cfg.setdefault("gateway_port", port or 0)
        cfg.setdefault("profile_gateways", "")
        cfg.setdefault("gateway_label", "Host gateway - every profile on one gateway")
        say(f"Panel:   gateway tile = {unit}" + (f" on :{port}" if port else ""))
    if "dashboard" not in cfg:
        cfg["dashboard"], cfg["dashboard_port"], cfg["dashboard_label"] = "krew-dashboard.service", DASHBOARD_PORT, "Krew - dashboard"
    if "janitor" not in cfg and not (REPO / "crew" / "units" / "krew-janitor.timer").exists():
        cfg["janitor"] = False


def install(a, kh: Path, place, say) -> bool:
    src = REPO / "panel"
    if not src.is_dir():
        return True
    if os.environ.get("KREW_WALL_REFUSED"):           # krew init: a Crissa home it was not given (krew_install_homes)
        say(f"refused  Control Panel tiles: {os.environ['KREW_WALL_REFUSED']}")
        return True
    place(src, kh / "panel", link=a.link, force=a.force, dry=a.dry_run, say=say)
    T = _tiles_module()
    cfg = dict(T.S.load("panel", path=kh / "krew.yaml").get("tiles") or {})
    if not str(cfg.get("janitor_report") or "").strip():
        jd = os.path.expanduser(str(T.S.load("paths", path=kh / "janitor.yaml").get("metrics_dir") or ""))
        cfg["janitor_report"] = (os.environ.get("KREW_JANITOR_SNAPSHOT")
                                 or str(Path(jd or kh / "janitor" / "metrics") / "janitor-latest.json"))
    asked = dict(cfg)
    hh = Path(os.path.expanduser(getattr(a, "hermes_home", "") or os.environ.get("HERMES_HOME") or str(_hermes_home())))
    host_tiles(cfg, kh, hh, say)
    d, why = T.target_dir(cfg)
    wall = d is not None and d.parent.is_dir() and not os.environ.get("KREW_WALL_REFUSED")
    no_engines = engines_unused(cfg, wall=wall)
    if no_engines:
        cfg["engines"] = {}
        say(f"Panel:   no engine tiles: {no_engines}")
    if d is None:
        say(f"Panel:   {why}: python3 {kh / 'panel' / 'krew-panel-tiles.py'} write")
        return True
    if why == "$CRISSA_HOME/panel.d" and not d.parent.is_dir():
        # Crissa is not installed here: write nothing into its home (marry says the same right after)
        say(f"Panel:   Crissa not installed (no {d.parent}): python3 {kh / 'panel' / 'krew-panel-tiles.py'} write once it is")
        return True
    if a.dry_run:
        say(f"write    {d / T.NAME}   (krew's {len(T.manifest(cfg)['tiles'])} tiles in the Control Panel's bottom section; {why})")
        return True
    r = T.write(cfg)
    # durable: what the installer chose (not what krew.yaml already said) is kept where `krew-panel-tiles write` reads it
    chose = {k: v for k, v in cfg.items() if k not in asked and k not in ("janitor_report",)}
    if "engines" in chose or chose:
        rp = kh / T.RESOLVED
        rp.write_text(json.dumps(chose, indent=1) + "\n", encoding="utf-8")
    say(f"Panel:   {r['written']}   (krew's {r['tiles']} tiles in the Control Panel's bottom section; {why}). "
        f"Take them out: python3 {kh / 'panel' / 'krew-panel-tiles.py'} remove")
    knowledge(d.parent, kh, say, hermes_home=hh)
    return True


KNOWLEDGE_MODEL = "intfloat/multilingual-e5-small"     # crew/local-services.json `embedding.repo`


def knowledge(state: Path, kh: Path, say, hermes_home: Path | None = None) -> Path:
    """<Crissa state home>/knowledge.d/krew.json (the kit's knowledge index, 2026-11-01): krew's docs, its shipped
    skills and what the krew builds ($KREW_HOME/built), plus krew's own docs index, so Crissa can explain any of
    them. `krew-panel-tiles.py remove` takes it out with the tiles."""
    f = state / "knowledge.d" / "krew.json"
    # The docs and skills are COPIED into Krew's own home: the folder the installer ran from may be a temporary one
    # (a download unpacked for the run), and an entry pointing into it dies with it. A second install replaces the copy.
    lasting = {}
    for name in ("docs", "skills"):
        src, dst = REPO / name, kh / "knowledge-src" / name
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            lasting[name] = str(dst)
        else:
            lasting[name] = str(src)
    body = {"id": "krew", "title": "Krew",
            "folders": {"docs": lasting["docs"], "skills": lasting["skills"], "built": str(kh / "built")},
            "index_db": str(kh / "docs-index" / "index.db"), "model": KNOWLEDGE_MODEL}
    if hermes_home is not None:
        body["pack_home"] = str(hermes_home)      # where this pack's profile configs live (the kit reads them to say if Ops is the backup)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, f)
    say(f"Knowledge: {f}   (krew's docs, skills and built/ in Crissa's knowledge index)")
    return f
