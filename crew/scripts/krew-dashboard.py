#!/usr/bin/env python3
"""krew: krew-dashboard.py - the Hermes web dashboard (the kanban board page) for THIS krew's Hermes home, on krew's own port.

A krew install had no dashboard of its own: the Control Panel's Krew tile pointed at the default home's unit (port 9119), so the board
never opened from a krew-only box (11-09). The home's own launcher is used before any `hermes` on PATH (a PATH one may be another
install's). Port: KREW_DASHBOARD_PORT, default 9129 (scripts/krew_install_panel_tiles.py DASHBOARD_PORT is the tile's copy of this
number; a test holds them equal). Binds 127.0.0.1 (Hermes's default)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import krew_hermes as KH  # noqa: E402

PORT = 9129


def main() -> int:
    port = int(os.environ.get("KREW_DASHBOARD_PORT") or PORT)
    path, os.environ["PATH"] = os.environ.get("PATH", ""), ""      # the home's own launcher first: a `hermes` on PATH may be another install's
    try:
        exe = KH.hermes_launcher()
    finally:
        os.environ["PATH"] = path
    exe = exe or KH.hermes_launcher()
    if not exe:
        print("krew-dashboard: no hermes launcher found (KREW_HERMES_BIN, the home's own, or PATH)", file=sys.stderr)
        return 1
    env = dict(os.environ, HERMES_HOME=str(KH.hermes_home()))
    os.execve(exe, [exe, "dashboard", "--port", str(port), "--no-open"], env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
