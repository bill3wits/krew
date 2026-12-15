"""Krew's no-outcalls default, carried by settings Hermes already has (part L8 step 1; it replaced Hermes patches 240 and 250).

Three layers, none of them a change to Hermes's own files:
  1. every profile's config.yaml carries the four native off keys (config/config.example.yaml);
  2. a MANAGED SCOPE folder, $KREW_HOME/managed/config.yaml, pins the same four keys for EVERY profile, present or
     made later, because Hermes lets a managed layer win over a profile's own file (user-guide/managed-scope.md);
  3. two environment lines in every process that starts Hermes: HERMES_MANAGED_DIR (Hermes reads it only from the
     launch environment, never from a .env) and HERMES_DISABLE_LAZY_INSTALLS=1 (the launch-time dependency sync
     and the default-plugin fetch). They are written for the gateway unit (a systemd drop-in), for the person's
     login session (environment.d) and as a file a shell can source ($KREW_HOME/outcalls.env).
What this does not reach: a hermes started in a shell that has neither line, in a profile that has none of the
four keys (see README, Outcalls)."""
from __future__ import annotations

from pathlib import Path

MANAGED = {"model_catalog": {"enabled": False}, "updates": {"check": False},
           "plugins": {"auto_update_check_hours": 0}, "security": {"allow_lazy_installs": False}}

_TEXT = ("# Krew: the no-outcalls keys, pinned for EVERY Hermes profile (Hermes's managed scope).\n"
         "# To turn one on for a profile, change it HERE; a profile's own config.yaml cannot override this file.\n"
         "model_catalog:\n  enabled: false      # the model list from hermes-agent.nousresearch.com every 20 min\n"
         "updates:\n  check: false             # Hermes's own start-up lookup for a newer Hermes (git ls-remote)\n"
         "plugins:\n  auto_update_check_hours: 0   # the daily PyPI / git lookup for plugin updates\n"
         "security:\n  allow_lazy_installs: false   # default-plugin clones from github.com and first-use package installs\n")


def managed_dir(kh) -> Path:
    return Path(kh) / "managed"


def outcall_env(kh) -> dict:
    return {"HERMES_MANAGED_DIR": str(managed_dir(kh)), "HERMES_DISABLE_LAZY_INSTALLS": "1"}


def _put(path: Path, text: str, say, what: str) -> None:
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.with_name(path.name + ".bak-before-krew-outcalls").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    path.write_text(text, encoding="utf-8")
    say(f"outcalls {what}: {path}")


def write_managed(kh, say) -> Path:
    d = managed_dir(kh)
    _put(d / "config.yaml", _TEXT, say, "managed scope (the four off keys, every profile)")
    return d


def write_env_files(kh, unit_dir, say) -> list[Path]:
    """The gateway drop-in, the session file and the sourceable file. Idempotent. The gateway restart is the person's."""
    env = outcall_env(kh)
    unit_dir = Path(unit_dir)
    drop = unit_dir / "hermes-gateway.service.d" / "krew-outcalls.conf"
    _put(drop, "# krew: no outcalls. After writing: systemctl --user daemon-reload && systemctl --user restart hermes-gateway\n"
         "[Service]\n" + "".join(f"Environment={k}={v}\n" for k, v in env.items()), say, "gateway environment")
    sess = unit_dir.parent.parent / "environment.d" / "krew-outcalls.conf"
    _put(sess, "# krew: no outcalls, for every program started in this login session (takes effect at the next login).\n"
         + "".join(f"{k}={v}\n" for k, v in env.items()), say, "login-session environment")
    sh = Path(kh) / "outcalls.env"
    _put(sh, "# krew: source this in a shell that starts hermes by hand:  . $KREW_HOME/outcalls.env\n"
         + "".join(f"export {k}={v}\n" for k, v in env.items()), say, "shell file")
    return [drop, sess, sh]


# The one outside lookup the keys cannot reach: Hermes's passive update check reads `updates.check` from the profile's
# OWN file, so a profile with no keys asks GitHub once (api.github.com, then `git ls-remote origin`). Both start from
# the checkout's `origin`. Krew's own update road names its source itself (the pin's repo), never `origin`, so the
# checkout's origin is parked on a local address: the check then fails on this machine and nothing leaves it.
PARKED_ORIGIN = "file:///dev/null/krew-hermes-updates-come-from-krew"


def _git(tree, *args):
    import subprocess
    return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True)


def park_origin(tree, say) -> bool:
    """Point `origin` of the Hermes checkout at a local address (the real URL is kept in `git config krew.upstream`).
    True when it changed something. A checkout without an origin is left alone."""
    cur = _git(tree, "remote", "get-url", "origin")
    if cur.returncode != 0:
        return False
    url = cur.stdout.strip()
    if url == PARKED_ORIGIN or not url.startswith(("http://", "https://", "git@", "ssh://", "git://")):
        return False
    _git(tree, "config", "krew.upstream", url)
    _git(tree, "remote", "set-url", "origin", PARKED_ORIGIN)
    say(f"outcalls the checkout's origin ({url}) is parked on a local address: Hermes's own update lookup stays on this machine")
    return True
