"""`krew-install.py brain show|set`: the brain on an EXISTING install (2026-11-08).

An install's brain was set once, by `init --endpoint --model` (or a preset), and changing models afterwards meant editing eight
profile configs by hand or re-running init with --switch-brains. This is the one setting:

    krew-install.py brain set --endpoint http://127.0.0.1:8005/v1 --model crew [--key-env NAME --api-key KEY] [--gateway-unit UNIT] [--dry-run]
    krew-install.py brain set --brains xai|claude|engines
    krew-install.py brain show [--json]

`set` lays ONE endpoint (base URL + model id) over every profile's model lines (the default profile and the eight, in the live
config AND krew's pack, a `.pre-switch-brains` backup of each: `krew_install_init.switch_brains`), and OWES the gateway restart
through krew's restart window (`$KREW_HOME/state/restart-owed.json`); it never restarts anything. `show` reads back what each
profile ACTUALLY points at and asks the endpoint what it serves (GET <base_url>/models): serving | model not served | unreachable.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

import krew_install_init as init

GATEWAY_UNIT = "hermes-gateway.service"        # krew's own name for the host gateway; --gateway-unit names another (krew-gateway.service on a renamed box)
PROFILES = ("default",) + init.CREW        # (the profiles a fresh install makes; show reads the ones this home has: init.profiles_in)


def add_args(ap) -> None:
    ap.add_argument("brain_action", nargs="?", choices=("show", "set"), help="brain: show = what each profile points at; set = lay one endpoint")
    ap.add_argument("--gateway-unit", default=GATEWAY_UNIT, help="brain set: the unit whose restart is owed (default %(default)s)")
    ap.add_argument("--json", action="store_true", help="brain show: machine-readable")


def config_of(hh: Path, p: str) -> Path:
    return hh / "config.yaml" if p == "default" else hh / "profiles" / p / "config.yaml"


def read_model(f: Path) -> dict:
    """{base_url, model, key_env} from the first `model:` block's two-space keys; {} when the file or block is absent."""
    try:
        t = f.read_text(encoding="utf-8")
    except OSError:
        return {}
    m = re.search(r"^model:\s*\n((?:[ \t]+.*\n?|\n)*)", t, re.M)
    if not m:
        return {}
    blk = m.group(1)
    got = {}
    for key, name in (("base_url", "base_url"), ("default", "model"), ("key_env", "key_env")):
        k = re.search(r"^  %s:\s*(\S+)" % key, blk, re.M)
        if k:
            got[name] = k.group(1)
    return got


def probe(base_url: str, key: str = "", timeout: float = 3.0):
    """(served model ids | None, error | ''): GET <base_url>/models on an OpenAI-compatible endpoint."""
    req = urllib.request.Request(base_url.rstrip("/") + "/models", headers={"Authorization": "Bearer " + key} if key else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode() or "{}")
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as e:
        return None, str(e)[:120]
    return [str(m.get("id")) for m in (d.get("data") or []) if isinstance(m, dict)], ""


def show_rows(hh: Path, probe_fn=probe) -> list[dict]:
    rows, cache = [], {}
    for p in ("default",) + init.profiles_in(hh):
        f = config_of(hh, p)
        cfg = read_model(f)
        row = {"profile": p, "file": str(f), "base_url": cfg.get("base_url", ""), "model": cfg.get("model", ""), "key_env": cfg.get("key_env", "")}
        if not cfg.get("base_url"):
            row["status"] = "no config" if not f.is_file() else "no model block"
        else:
            if cfg["base_url"] not in cache:
                cache[cfg["base_url"]] = probe_fn(cfg["base_url"])
            ids, err = cache[cfg["base_url"]]
            row["served"] = ids
            row["status"] = ("unreachable (%s)" % err) if ids is None else ("serving" if cfg.get("model") in ids else "model not served (serves %s)" % (", ".join(ids) or "nothing"))
        rows.append(row)
    return rows


def set_brain(hh: Path, kh: Path, a, say, *, owe=None) -> int:
    brains = init.resolve_brains(getattr(a, "brains", ""), getattr(a, "endpoint", ""), getattr(a, "model", ""))
    key_env = a.key_env or brains["crew"].get("key_env") or "KREW_MODEL_API_KEY"
    key = a.api_key or os.environ.get(key_env, "")
    dry = bool(a.dry_run)
    for brain in ("ops", "crew"):
        say(f"brain    {brain}: {brains[brain]['base_url']} model {brains[brain]['model']} (preset {brains['name']})")
    done = init.switch_brains(hh, kh, brains, key_env, key, say, dry=dry)
    if dry:
        say("brain    dry run: nothing written, no restart owed")
        return 0
    if not done:
        say("brain    every config already points there: nothing changed, no restart owed")
        return 0
    why = "the brain moved to %s model %s (%d config files)" % (brains["crew"]["base_url"], brains["crew"]["model"], len(done))
    if owe is None:
        sys.path.insert(0, str(init.REPO / "window" / "lib"))
        import restart_window as rw
        owe = lambda unit, why_, by: rw.owe_restart(unit, why_, by, path=kh / "state" / "restart-owed.json")
    owe(a.gateway_unit, why, "krew-install brain set")
    say(f"brain    restart OWED for {a.gateway_unit} through the restart window (nothing restarted)")
    return 0


def run(a, hh: Path, kh: Path, say) -> int:
    if a.brain_action == "set":
        return set_brain(hh, kh, a, say)
    if a.brain_action in (None, "show"):
        rows = show_rows(hh)
        if a.json:
            say(json.dumps(rows, indent=1))
        else:
            for r in rows:
                say("%-8s %-30s %-14s %s" % (r["profile"], r["base_url"] or "-", r["model"] or "-", r["status"]))
        return 1 if any(r["status"].startswith(("unreachable", "model not served")) for r in rows) else 0
    return 2
