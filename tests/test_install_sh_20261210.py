"""The repo's root install.sh (12-10). The Crissa kit's pack Download looks for an install.sh in an unpacked pack and
shows the person its command; Krew's real first step is `python3 scripts/krew-install.py init`. This file is that
step as one script. It is only read and syntax-checked here: nothing runs it."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SH = ROOT / "install.sh"


def test_install_sh_exists_and_is_executable():
    assert SH.is_file()
    assert os.access(SH, os.X_OK)


def test_install_sh_passes_bash_n():
    r = subprocess.run(["bash", "-n", str(SH)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_install_sh_names_the_right_script_and_the_right_step():
    text = SH.read_text(encoding="utf-8")
    assert (ROOT / "scripts" / "krew-install.py").is_file()
    assert "scripts/krew-install.py" in text
    assert "set -e" in text
    assert 'cd "$(dirname' in text, "it cds to its own folder"
    assert '"$@"' in text, "arguments pass through"
    assert " init" in text, "no arguments = the one guided step"
    assert "python3 is not installed" in text, "a plain refusal line when python3 is missing"


def test_install_sh_is_listed_in_the_allow_list():
    import json
    man = json.loads((ROOT / "config" / "krew-packages.json").read_text(encoding="utf-8"))
    listed = [f for p in man["packages"].values() for f in p.get("files", [])]
    assert "install.sh" in listed


def test_install_sh_has_no_machine_path_or_login():
    text = SH.read_text(encoding="utf-8")
    assert "/home/" not in text and "/data/" not in text and "/Users/" not in text
