"""Krew search migration: move existing profiles from the old
`searxng` web-search backend onto Krew's own `searxng-krew` provider plugin.

WHY. Part L8 (RESULT-20261212-k29-part-L8-minimise-patches.md) retired Hermes patch 220, the
SearXNG query guard, and moved it into Krew's own plugin `plugins/krew-searxng`, which Hermes
loads as the web-search provider `searxng-krew` (enabled as `web/krew-searxng`). A fresh install
gets all of that from `krew_install_local.search` -> `point_profiles`. An install made BEFORE
that move (the 0.21.4 / 1.0.6 era) instead has, in every profile:

    config.yaml:  web.search_backend: searxng   (the built-in backend, i.e. patch 220)
    .env:         SEARXNG_URL=http://127.0.0.1:<port>
    and no plugins/web/krew-searxng, no `web/krew-searxng` in plugins.enabled.

Once patch 220 is gone, such a profile loses web search: the backend it names no longer carries
the guard, and nothing provides `searxng-krew`. Crissa's result names the gap exactly: "there is
no migration for web.search_backend: searxng to searxng-krew ... Needs a migration step before
this reaches an installed box."

WHAT IT DOES, per profile that is a target:
  1. a timestamped `.bak` copy of config.yaml (config.yaml.bak-YYYYmmdd-HHMMSS),
  2. installs plugins/web/krew-searxng  (krew_install_local.place_search_plugin),
  3. enables `web/krew-searxng`         (same call: it adds the key to plugins.enabled),
  4. flips web.search_backend to `searxng-krew` (only that key; every other line kept).

WHO IS A TARGET:
  - web.search_backend: searxng            (the old key), or
  - SEARXNG_URL set in the profile's .env and the krew-searxng plugin not fully in place
    (backend absent, or already searxng-krew but the plugin/key missing -> repair).

WHO IS LEFT ALONE:
  - no search at all (no searxng backend, no SEARXNG_URL),
  - a different explicit backend (brave, ddgs, ...): the profile chose it; untouched,
  - already migrated (searxng-krew + plugin installed + key enabled): untouched.

It does NOT fetch, install or start SearXNG itself, and never writes .env: pointing an old
profile at the already-running local SearXNG is all it does (SEARXNG_URL stays as it was; a
missing one is reported, never invented). Idempotent: a second run changes nothing.

Run:  python3 scripts/krew_search_migrate.py --hermes-home DIR [--dry] [--really-here]
A home that is this account's own live Hermes root is refused unless --really-here is given (a .bak is
always kept). Unit tests: tests/test_krew_search_migrate.py.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
for _p in (HERE, REPO / "crew" / "lib"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import krew_install_local as K  # noqa: E402  (profile_homes, read_env, place_search_plugin)
import krew_hermes as KH  # noqa: E402  where Hermes lives

SEARCH_BACKEND = K.SEARCH_BACKEND        # "searxng-krew"
SEARCH_PLUGIN = K.SEARCH_PLUGIN          # "krew-searxng"
SEARCH_PLUGIN_KEY = K.SEARCH_PLUGIN_KEY  # "web/krew-searxng"
OLD_BACKEND = "searxng"                  # the pre-L8 key (patch 220's backend)

def _is_live_root(home: Path) -> bool:
    """True when `home` is (or is inside) the Hermes root this account's krew runs on (raw and resolved)."""
    live = {str(KH.hermes_home()), str(KH.hermes_home().resolve())}
    forms = {str(home), str(home.resolve())}
    return any(f == l or f.startswith(l + os.sep) for f in forms for l in live)


def read_search_backend(text: str) -> str | None:
    """The value of web.search_backend (quotes and trailing comment stripped), None if absent."""
    lines = text.splitlines()
    try:
        i = next(n for n, ln in enumerate(lines) if re.match(r"^web:\s*(#.*)?$", ln))
    except StopIteration:
        return None
    j = i + 1
    while j < len(lines) and (not lines[j].strip() or lines[j].startswith((" ", "\t", "#"))):
        j += 1
    for ln in lines[i + 1:j]:
        m = re.match(r"^\s+search_backend:\s*(.*?)\s*(?:#.*)?$", ln)
        if m:
            return m.group(1).strip().strip("'\"") or None
    return None


def plugin_state(home: Path) -> tuple[bool, bool]:
    """(installed, enabled) of the krew-searxng provider: dir under plugins/web/, key under plugins.enabled."""
    installed = (home / "plugins" / "web" / SEARCH_PLUGIN).is_dir()
    enabled = False
    cfg = home / "config.yaml"
    if cfg.is_file():
        enabled = bool(re.search(r"^\s+- %s\s*$" % re.escape(SEARCH_PLUGIN_KEY),
                                 cfg.read_text(encoding="utf-8"), re.M))
    return installed, enabled


def flip_search_backend(text: str, value: str = SEARCH_BACKEND) -> str:
    """config.yaml with web.search_backend set to `value`; every other line kept. The key joins an
    existing web: block, or a minimal web: block is appended when the config has none."""
    lines = text.splitlines()
    try:
        i = next(n for n, ln in enumerate(lines) if re.match(r"^web:\s*(#.*)?$", ln))
    except StopIteration:
        tail = lines + ([""] if lines and lines[-1].strip() else []) + ["web:", f"  search_backend: {value}"]
        return "\n".join(tail) + "\n"
    j = i + 1
    while j < len(lines) and (not lines[j].strip() or lines[j].startswith((" ", "\t", "#"))):
        j += 1
    block = lines[i + 1:j]
    pat = re.compile(r"^(\s+)search_backend:.*$")
    hit = next((n for n, ln in enumerate(block) if pat.match(ln)), None)
    if hit is None:
        block.insert(0, f"  search_backend: {value}")
    else:
        block[hit] = pat.sub(lambda m: f"{m.group(1)}search_backend: {value}", block[hit])
    return "\n".join(lines[:i + 1] + block + lines[j:]) + "\n"


def needs_migration(home: Path) -> tuple[bool, str]:
    """(should this profile move, why). Reasons are report lines; "" with False = leave alone.

    Precedence: already-complete -> skip; a genuinely different explicit backend -> skip (the profile
    chose it); otherwise a krew-search shape (old `searxng`, `searxng-krew` missing its plugin, or
    SEARXNG_URL with no backend) -> move."""
    cfg = home / "config.yaml"
    if not cfg.is_file():
        return False, "no config.yaml to re-point"
    text = cfg.read_text(encoding="utf-8")
    backend = read_search_backend(text)
    installed, enabled = plugin_state(home)
    has_url = bool(K.read_env(home / ".env").get("SEARXNG_URL"))
    if backend == SEARCH_BACKEND and installed and enabled:
        return False, "already migrated (searxng-krew + plugin + key)"
    if backend is not None and backend not in (OLD_BACKEND, SEARCH_BACKEND):
        return False, f"a different backend ({backend}) — left alone"
    if backend == OLD_BACKEND:
        return True, f"web.search_backend is the old '{OLD_BACKEND}'"
    if backend == SEARCH_BACKEND:
        return True, "searxng-krew backend but the plugin/key is incomplete — repaired"
    if has_url:
        return True, "SEARXNG_URL set without a complete krew-searxng backend"
    return False, "no search configured"


def migrate_home(hh: Path, say, *, dry: bool = False, really_here: bool = False) -> dict:
    """Migrate every profile under hh (the default home + profiles/*). Returns {moved, skipped}."""
    hh = Path(hh)
    if _is_live_root(hh) and not really_here:
        raise SystemExit(f"refused: {hh} is this account's own live Hermes home; "
                         "run on a copy, or pass --really-here to change it (a .bak of each config is kept)")
    moved: list[str] = []
    skipped: list[tuple[str, str]] = []
    for home in K.profile_homes(hh):
        name = home.name or str(home)
        ok, why = needs_migration(home)
        if not ok:
            skipped.append((name, why))
            say(f"skip   {name}: {why}")
            continue
        cfg = home / "config.yaml"
        env_url = K.read_env(home / ".env").get("SEARXNG_URL")
        moved.append(name)
        say(f"move   {name}: {why}")
        if dry:
            continue
        stamp = time.strftime("%Y%m%d-%H%M%S")
        bak = cfg.with_name(f"{cfg.name}.bak-{stamp}")
        shutil.copyfile(cfg, bak)                       # 1. timestamped .bak before any edit
        say(f"bak    {bak}")
        K.place_search_plugin(home, say, dry=False)     # 2+3. install plugins/web/krew-searxng + enable the key
        text = cfg.read_text(encoding="utf-8")
        new = flip_search_backend(text)                 # 4. flip the backend key only
        if new != text:
            tmp = cfg.with_name(cfg.name + ".krew-tmp")
            tmp.write_text(new, encoding="utf-8")
            os.replace(tmp, cfg)
            say(f"flip   {name}: web.search_backend -> {SEARCH_BACKEND}")
        if not env_url:
            say(f"warn   {name}: no SEARXNG_URL in .env — the plugin is in place but search needs the URL "
                "(left as found; krew-install --search or the operator sets it)")
    if not moved:
        say("same     every profile is already on searxng-krew (or not a search profile)")
    return {"moved": moved, "skipped": skipped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--hermes-home", required=True, type=Path, help="the Hermes home to migrate")
    ap.add_argument("--really-here", action="store_true", help="allow this account's own live Hermes home")
    ap.add_argument("--dry", action="store_true", help="say what would move; write nothing")
    a = ap.parse_args(argv)
    report = migrate_home(a.hermes_home, print, dry=a.dry, really_here=a.really_here)
    print(f"\n{len(report['moved'])} moved, {len(report['skipped'])} left alone"
          + (" (dry run)" if a.dry else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())