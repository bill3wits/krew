"""Gateway hook: on gateway:startup, if Crissa left a restart marker, run `crissa_gw_restart.py back` detached (it waits for
her API to answer, pages her once and clears the marker). Any other event, or no marker: nothing."""
import os
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ.get("KREW_HOME", str(Path.home() / ".krew")))
_HERMES_HOME = Path(os.environ.get("HERMES_HOME") or Path(__file__).resolve().parents[2])   # <home>/hooks/crissa-back/handler.py
MARKER = Path(os.environ.get("KREW_CRISSA_GW_MARKER", str(_HERMES_HOME / "crissa-gw-restart.json")))
SCRIPT = Path(os.environ.get("KREW_CRISSA_GW_SCRIPT", str(HOME / "crew" / "lib" / "crissa_gw_restart.py")))


def handle(event_type, context=None):
    if event_type != "gateway:startup" or not MARKER.exists() or not SCRIPT.is_file():
        return
    subprocess.Popen([sys.executable, str(SCRIPT), "back"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
