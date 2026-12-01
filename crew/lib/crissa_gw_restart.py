#!/usr/bin/env python3
"""Crissa restarts her own gateway from her chat, and says she is back (the User 2026-10-24; ported to krew 2026-11-08).

  crissa_gw_restart.py go "<why>"   marker first, then the restart handed to systemd-run (it survives her turn)
  crissa_gw_restart.py back         at gateway startup (hooks/crissa-back): marker? -> page her once, clear it

For her own gateway SHE is the owner (the User 2026-11-08: "she is treated as User in that case. Only she knows when okay
to restart her own. She has a failsafe every time too."): no restart window and no card. The failsafe is this: she says
"I'm going in for a restart, be sure I come out" BEFORE `go`; `go` writes the marker and prints what the restart cuts off
(never a gate); the unit comes back and `back` wakes her once, so she says she is back, or what is wrong. The unit comes from
the topology in force (hermes_topology), never a literal; KREW_CRISSA_GATEWAY_UNIT names another. Nothing here is run by a
test or an install: the first live restart is hers.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "window" / "lib"))
import krew_hermes as KH  # noqa: E402  where Hermes lives

MARKER = Path(os.environ.get("KREW_CRISSA_GW_MARKER", str(KH.hermes_home() / "crissa-gw-restart.json")))
READY_WAIT_S = 120          # how long `back` waits for the API to answer: readiness, not a delay
PREFIX = "Message from the system (not the owner speaking): "


def unit() -> str:
    """The gateway unit that serves her under the topology in force (host: the one host unit)."""
    named = os.environ.get("KREW_CRISSA_GATEWAY_UNIT", "").strip()
    if named:
        return named
    import hermes_topology as topo
    return topo.HOST_UNIT if topo.is_host() else topo._unit_name("crissa")   # HOST_UNIT is KREW_GATEWAY_UNIT when named


def restart_cmd(now: float, u: str | None = None) -> list[str]:
    return ["systemd-run", "--user", f"--unit=crissa-gw-restart-{int(now)}", "--collect",
            "systemctl", "--user", "restart", u or unit()]


def write_marker(why: str, who: str = "crissa", now: float | None = None, path: Path | None = None) -> dict:
    p = path or MARKER
    m = {"who": who, "why": (why or "").strip()[:300], "ts": time.time() if now is None else now}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(m) + "\n")
    os.replace(tmp, p)
    return m


def take_marker(path: Path | None = None) -> dict | None:
    """Read and clear the marker in one step (a second startup never wakes her twice)."""
    p = path or MARKER
    try:
        m = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    try:
        p.unlink()
    except OSError:
        pass
    return m if isinstance(m, dict) else None


def wake_text(m: dict, now: float | None = None) -> str:
    took = max(0, int((time.time() if now is None else now) - float(m.get("ts") or 0)))
    return ("You are back from the gateway restart you started"
            + (f" ({m['why']})" if m.get("why") else "") + f", {took} s ago. "
            "Check yourself in one look, then tell the owner out loud and here, one line: "
            "\"All set, I'm back, all good\" - or plainly what is wrong.")


def _find_window_lib() -> str:
    """Put krew's window/lib on sys.path (restart_window and its siblings live there). In the repo it is two levels above
    crew/lib; in an INSTALLED home (the 2026-11-09 H night: the restart printed "ear/speech/API: unread (ModuleNotFoundError)")
    it is <krew home>/window/lib, which the installer now copies; KREW_WINDOW_LIB names another. Returns the folder used."""
    krew_home = Path(os.environ.get("KREW_HOME", str(Path.home() / ".krew")))
    for d in (os.environ.get("KREW_WINDOW_LIB", ""), str(HERE.parent.parent / "window" / "lib"), str(krew_home / "window" / "lib")):
        if d and (Path(d) / "restart_window.py").is_file():
            if d not in sys.path:
                sys.path.insert(0, d)
            return d
    raise ModuleNotFoundError("restart_window (no window/lib beside crew/ or in the krew home)")


def running_now() -> str:
    """What a restart cuts off, for her to know (never a gate)."""
    bits = []
    try:
        _find_window_lib()
        import restart_window as rw
        bits.append(f"ear/speech/API: {rw.busy_now(unit()) or 'quiet'}")
    except Exception as e:  # noqa: BLE001
        bits.append(f"ear/speech/API: NOT CHECKED ({type(e).__name__}: the window library is not installed beside crew/; "
                    "look yourself before `go`: is the owner talking to you?)")
    try:
        p = subprocess.run([os.environ.get("HERMES_BIN", "hermes"), "-p", "ada", "kanban", "list", "--json"],
                           capture_output=True, text=True, timeout=20)
        rows = json.loads(p.stdout) if p.returncode == 0 else []
        bits.append(f"kanban workers running: {sum(1 for r in rows if isinstance(r, dict) and r.get('status') == 'running')}")
    except Exception as e:  # noqa: BLE001
        bits.append(f"kanban: unread ({type(e).__name__})")
    return "; ".join(bits)


def go(why: str, runner=subprocess.run) -> int:
    print("cuts off: " + running_now(), flush=True)
    write_marker(why)
    p = runner(restart_cmd(time.time()), capture_output=True, text=True)
    print((p.stdout or p.stderr or "").strip()[:300], flush=True)
    return p.returncode


def _api_up(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def page(text: str, timeout: float = 120.0) -> str:
    """Send her one message the way the owner's chat does: her own gateway's chat completions with her own key."""
    import hermes_endpoint as ep
    body = json.dumps({"model": "crissa", "messages": [{"role": "user", "content": PREFIX + text[:800]}],
                       "stream": False}).encode()
    req = urllib.request.Request(ep.url("crissa"), data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + ep.key("crissa")})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
        return str((data.get("choices") or [{}])[0].get("message", {}).get("content") or "")[:300]
    except urllib.error.HTTPError as e:
        return f"page http {e.code}"
    except Exception as e:  # noqa: BLE001
        return f"page failed: {type(e).__name__}"


def back(page_fn=None, up=None) -> int:
    m = take_marker()
    if not m:
        return 0
    if up is None:
        import hermes_endpoint as ep
        url = ep.health_url("crissa")
        up = lambda: _api_up(url)  # noqa: E731
    end = time.time() + READY_WAIT_S
    while not up() and time.time() < end:
        time.sleep(1)
    print((page_fn or page)(wake_text(m)), flush=True)
    return 0


if __name__ == "__main__":
    verb = sys.argv[1] if len(sys.argv) > 1 else ""
    if verb == "go":
        sys.exit(go(" ".join(sys.argv[2:]) or "no reason given"))
    if verb == "back":
        sys.exit(back())
    print(__doc__)
    sys.exit(2)
