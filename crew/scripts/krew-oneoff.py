#!/usr/bin/env python3
"""krew-oneoff: a throwaway team for one job, from one small file (k29 part U).

    krew-oneoff.py check FILE            read the job file and say what is wrong (changes nothing)
    krew-oneoff.py up FILE               make the throwaway board, file the fenced cards, quiet the announcer for it
    krew-oneoff.py run [BOARD]           start the parts within the worker limit; heat stop, time limit, status lines
    krew-oneoff.py watch [BOARD]         the same guards and status lines, starts nothing
    krew-oneoff.py gather [BOARD]        one page: each part's result, what failed, what the Parallax gate refused
    krew-oneoff.py down [BOARD]          archive the board, remove what `up` made, keep the reports; safe twice

BOARD may be left out while exactly one team is up. --dry-run (before or after the step) prints every board command
and runs none. Plain job file: crew/config/oneoff.example.yaml. Design and limits: crew/lib/krew_oneoff.py.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import krew_oneoff as K  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="krew-oneoff", description="A one-off team from one file.")
    ap.add_argument("--dry-run", action="store_true", help="print every board command, run none")
    sub = ap.add_subparsers(dest="step", required=True)
    for name in ("check", "up"):
        s = sub.add_parser(name)
        s.add_argument("file")
        s.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
    for name in ("run", "watch"):
        s = sub.add_parser(name)
        s.add_argument("board", nargs="?")
        s.add_argument("--once", action="store_true", help="one look, then stop")
        s.add_argument("--interval", type=float, default=30.0, help="seconds between looks (default 30)")
        s.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
    for name in ("gather", "down"):
        s = sub.add_parser(name)
        s.add_argument("board", nargs="?")
        s.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    board = K.Board(dry_run=a.dry_run)
    try:
        if a.step == "check":
            job, faults, notes = K.check(K.load_file(Path(a.file)))
            for n in notes:
                print(f"note: {n}")
            if faults:
                print(f"{a.file} has {len(faults)} fault(s):\n  - " + "\n  - ".join(faults))
                return 2
            print(f"{a.file} is good: {len(job['parts'])} part(s), {job['workers']} worker(s) at once.")
            return 0
        if a.step == "up":
            K.up(Path(a.file), board)
            return 0
        slug = K.pick_slug(a.board)
        if a.step in ("run", "watch"):
            return K.run_loop(slug, board, dispatch=(a.step == "run"), once=a.once, interval=a.interval)
        if a.step == "gather":
            K.gather(slug, board)
            return 0
        return K.down(slug, board)
    except K.OneoffError as e:
        print(str(e))
        return 2
    except KeyboardInterrupt:
        print("Stopped. The team is still up; look again with: krew-oneoff watch")
        return 130


if __name__ == "__main__":
    sys.exit(main())
