"""crissa-needs-watch.py run as the INSTALLED copy (k29, 2026-12-12).

`krew-crew-install --crons` copies the monitor script into $HERMES_HOME/profiles/crissa/scripts/, where no `lib/` sits
beside it; Hermes's cron ran it there and every tick died on `import krew_hermes` (every 11 minutes since 2026-12-10).
The script now finds krew_hermes.py in the installed crew/lib under $KREW_HOME as well."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "crew" / "scripts" / "crissa-needs-watch.py"


def _installed_copy(tmp_path: Path, with_lib: bool) -> tuple[Path, dict]:
    krew_home = tmp_path / "krewhome"
    if with_lib:
        (krew_home / "crew" / "lib").mkdir(parents=True)
        shutil.copyfile(ROOT / "crew" / "lib" / "krew_hermes.py", krew_home / "crew" / "lib" / "krew_hermes.py")
    scripts = tmp_path / "hermes" / "profiles" / "crissa" / "scripts"
    scripts.mkdir(parents=True)
    text = SRC.read_text(encoding="utf-8")
    head = text.split("def _krew_home", 1)[0]                     # the import preamble only: nothing is read or called
    (scripts / SRC.name).write_text(head + "\nprint('imported', KH.__name__)\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "KREW_CREW_LIB")}
    env.update(KREW_HOME=str(krew_home), HOME=str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    return scripts / SRC.name, env


def test_the_installed_copy_finds_krew_hermes_in_the_installed_crew_lib(tmp_path):
    script, env = _installed_copy(tmp_path, with_lib=True)
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert r.returncode == 0 and "imported krew_hermes" in r.stdout, r.stderr


def test_without_any_installed_lib_it_still_fails_loudly_not_silently(tmp_path):
    script, env = _installed_copy(tmp_path, with_lib=False)
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert r.returncode != 0 and "krew_hermes" in r.stderr


def test_run_from_the_repo_still_works(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = subprocess.run([sys.executable, "-c", "import runpy,sys; sys.argv=['x','--help']; "
                        f"src=open({str(SRC)!r}).read().split('def _krew_home',1)[0]; exec(compile(src, {str(SRC)!r}, 'exec'), "
                        f"{{'__file__': {str(SRC)!r}, '__name__': 'x'}})"], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
