"""krew_oneoff: a one-off team from ONE small file (k29 part U, the owner 2026-12-13: "build the one-off team into Krew").

A job file lists a title, some parts (each with a role or `route: ada`, the task, a "done when" line and the one
folder it may write in) and a few limits. Five steps, driven by crew/scripts/krew-oneoff.py:

    up FILE      check the file, make a throwaway board, file the fenced cards, quiet the announcer for THIS board
    run          start the parts within the worker limit; heat stop, time limit, one status line per part
    watch        the same guards and status lines, starts nothing
    gather       one page: each part's result, what failed, what the Parallax gate refused
    down         archive the board, remove what `up` made, keep the reports; safe twice

Only the Hermes kanban CLI that krew already uses is called (boards create / rm, create, list, show, block, reclaim,
unblock, dispatch): no patch on Hermes, no network, nothing spoken. The command is HERMES_BIN (a test points it at
a fake). A small record of what `up` made lives in $KREW_ONEOFF_HOME (default $KREW_HOME/oneoff); `down` refuses any
board that has no record there.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import krew_hermes as KH  # noqa: E402
import krew_yaml as yaml  # noqa: E402

ROLES = ("ada", "bash", "steward", "vera", "scout", "lila", "judge")
TOP_KEYS = {"title", "parts", "workers", "minutes_per_part", "heat", "announce"}
PART_KEYS = {"id", "role", "route", "task", "done_when", "folder"}
HEAT_KEYS = {"cpu", "half", "card"}
DEFAULT_HEAT = {"cpu": 85.0, "half": 90.0, "card": 90.0}     # the house rule: stop at 85 / 90 / 90
RESUME_MARGIN = 3.0                                          # resume only this far under the line (no flapping)
MAX_WORKERS = 4
MAX_PARTS = 12
# Where a part may never be told to write: the owner's running installs.
PROTECTED = (".krew", ".hermes-krew", "krew", ".crissa", "crissa-1.0.23")   # plus the Hermes root, asked of krew_hermes
DONE_STATES = {"done", "archived"}
HELD_BY = "krew-oneoff"


class OneoffError(Exception):
    """A refusal in plain words (what is wrong and what to change)."""


# ---------------------------------------------------------------- places

def krew_home() -> Path:
    return Path(os.path.expanduser(os.environ.get("KREW_HOME") or "~/.krew"))


def oneoff_home() -> Path:
    v = os.environ.get("KREW_ONEOFF_HOME")
    return Path(os.path.expanduser(v)) if v else krew_home() / "oneoff"


def report_dir() -> Path:
    v = os.environ.get("KREW_ONEOFF_REPORTS")
    return Path(os.path.expanduser(v)) if v else krew_home() / "oneoff-reports"


def quiet_dir() -> Path:
    """One empty file per quiet board; plugins/team-crissa reads it before it announces a card of that board."""
    v = os.environ.get("KREW_QUIET_BOARDS_DIR")
    return Path(os.path.expanduser(v)) if v else KH.hermes_home() / "krew-quiet-boards"


def hermes_bin() -> str:
    return os.environ.get("HERMES_BIN") or "hermes"


def t0_log() -> Path:
    v = os.environ.get("KREW_T0_LOG")
    return Path(os.path.expanduser(v)) if v else krew_home() / "logs" / "tier0-hits.jsonl"


# ---------------------------------------------------------------- the file

def _is_protected(folder: Path, home: Path | None = None) -> str:
    home = home or Path(os.environ.get("KREW_REAL_HOME") or Path.home())
    for root in [home / n for n in PROTECTED] + [KH.hermes_home()]:
        try:
            folder.relative_to(root)
            return str(root)
        except ValueError:
            continue
    return ""


def load_file(path: Path) -> dict:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise OneoffError(f"Cannot read {path}: {e.strerror or e}.")
    try:
        doc = yaml.safe_load(text)
    except Exception as e:  # noqa: BLE001 - any parser error is one plain refusal
        raise OneoffError(f"{path} is not valid YAML or JSON ({str(e).splitlines()[0][:120]}).")
    if not isinstance(doc, dict):
        raise OneoffError(f"{path} must hold one job: a title and a list of parts.")
    return doc


def check(doc: dict) -> tuple[dict, list[str], list[str]]:
    """(the job with defaults filled, faults, notes). A job with any fault is refused."""
    faults: list[str] = []
    notes: list[str] = []
    for k in sorted(set(doc) - TOP_KEYS):
        faults.append(f"Unknown line '{k}'. Allowed: {', '.join(sorted(TOP_KEYS))}.")
    title = doc.get("title")
    if not isinstance(title, str) or not title.strip():
        faults.append("The job needs a title.")
    workers = doc.get("workers", 1)
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= MAX_WORKERS:
        faults.append(f"workers must be a whole number from 1 to {MAX_WORKERS} (default 1: one brain is shared).")
        workers = 1
    minutes = doc.get("minutes_per_part", 30)
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes <= 0:
        faults.append("minutes_per_part must be a number above 0 (default 30).")
        minutes = 30
    heat = dict(DEFAULT_HEAT)
    raw_heat = doc.get("heat")
    if raw_heat is not None:
        if not isinstance(raw_heat, dict):
            faults.append("heat must list cpu, half and card limits in degrees C.")
        else:
            for k in sorted(set(raw_heat) - HEAT_KEYS):
                faults.append(f"Unknown heat line '{k}'. Allowed: cpu, half, card.")
            for k in HEAT_KEYS & set(raw_heat):
                v = raw_heat[k]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not 40 <= v <= 110:
                    faults.append(f"heat {k} must be a temperature in C between 40 and 110.")
                else:
                    heat[k] = float(v)
                    if v > DEFAULT_HEAT[k]:
                        notes.append(f"heat {k} {v:g} C is above the house line of {DEFAULT_HEAT[k]:g} C.")
    announce = doc.get("announce", False)
    if not isinstance(announce, bool):
        faults.append("announce must be true or false (default false: nothing is said aloud).")
        announce = False
    parts_in = doc.get("parts")
    parts: list[dict] = []
    if not isinstance(parts_in, list) or not parts_in:
        faults.append("The job needs a list of parts (at least one).")
        parts_in = []
    if len(parts_in) > MAX_PARTS:
        faults.append(f"A one-off team has at most {MAX_PARTS} parts; this has {len(parts_in)}.")
    seen_ids: set[str] = set()
    for i, p in enumerate(parts_in, 1):
        tag = f"Part {i}"
        if not isinstance(p, dict):
            faults.append(f"{tag} must list a role (or route: ada), a task, a done_when line and a folder.")
            continue
        for k in sorted(set(p) - PART_KEYS):
            faults.append(f"{tag}: unknown line '{k}'. Allowed: {', '.join(sorted(PART_KEYS))}.")
        pid = str(p.get("id") or f"p{i}").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,30}", pid):
            faults.append(f"{tag}: id '{pid}' may use letters, numbers, - and _ only.")
        if pid in seen_ids:
            faults.append(f"{tag}: id '{pid}' is used twice.")
        seen_ids.add(pid)
        role, route = p.get("role"), p.get("route")
        if role and route:
            faults.append(f"{tag}: give a role or route: ada, not both.")
        elif not role and not route:
            faults.append(f"{tag}: give a role ({', '.join(ROLES)}) or route: ada.")
        elif role and (not isinstance(role, str) or role.strip().lower() not in ROLES):
            extra = " Crissa is the front door, never a card's worker." if str(role).strip().lower() == "crissa" else ""
            faults.append(f"{tag}: role '{role}' is not one of {', '.join(ROLES)}.{extra}")
        elif route and str(route).strip().lower() != "ada":
            faults.append(f"{tag}: the only route is 'ada'.")
        for k, what in (("task", "the task in plain words"), ("done_when", "a done_when line")):
            v = p.get(k)
            if not isinstance(v, str) or not v.strip():
                faults.append(f"{tag}: needs {what}.")
        folder_s = p.get("folder")
        folder = None
        if not isinstance(folder_s, str) or not folder_s.strip():
            faults.append(f"{tag}: needs the one folder it may write in.")
        else:
            folder = Path(os.path.expanduser(folder_s.strip()))
            if not folder.is_absolute():
                faults.append(f"{tag}: folder '{folder_s}' must be a full path (starting with / or ~).")
                folder = None
            else:
                folder = Path(os.path.normpath(folder))
                hit = _is_protected(folder)
                if hit:
                    faults.append(f"{tag}: folder {folder} is inside {hit}, which is a running install. Pick a scratch folder.")
                elif str(folder) == "/" or len(folder.parts) < 3:
                    faults.append(f"{tag}: folder {folder} is too wide. Pick a folder made for this job.")
        parts.append({"id": pid, "role": (str(role).strip().lower() if role else ""),
                      "route": (str(route).strip().lower() if route else ""),
                      "task": str(p.get("task") or "").strip(), "done_when": str(p.get("done_when") or "").strip(),
                      "folder": str(folder) if folder else ""})
    if announce:
        notes.append("announce is true: finished parts will be read aloud through the Wall.")
    job = {"title": (title or "").strip() if isinstance(title, str) else "", "workers": workers,
           "minutes_per_part": float(minutes), "heat": heat, "announce": announce, "parts": parts}
    return job, faults, notes


# ---------------------------------------------------------------- the board command

class Board:
    """The only door to Hermes: `hermes kanban ...`. dry_run prints each command and runs none."""

    def __init__(self, dry_run: bool = False, out=None):
        self.dry_run = dry_run
        self.out = out or sys.stdout
        self.calls: list[list[str]] = []

    def run(self, *args: str, timeout: int = 90) -> tuple[int, str]:
        cmd = [hermes_bin(), "kanban", *args]
        self.calls.append(cmd)
        if self.dry_run:
            print("would run: " + " ".join(shlex.quote(c) for c in cmd), file=self.out)
            return 0, ""
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as e:
            return 127, f"{type(e).__name__}: {e}"
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    def on(self, slug: str, *args: str, timeout: int = 90) -> tuple[int, str]:
        return self.run("--board", slug, *args, timeout=timeout)

    def tasks(self, slug: str) -> list[dict] | None:
        rc, out = self.on(slug, "list", "--json", "--archived")
        if self.dry_run:
            return []
        if rc != 0:
            return None
        try:
            data = json.loads(out[out.index("["):] if "[" in out else out)
        except ValueError:
            return None
        if isinstance(data, dict):
            data = data.get("tasks") or []
        return [t for t in data if isinstance(t, dict)]


# ---------------------------------------------------------------- the record

def _slug_text(s: str) -> str:
    t = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return t[:30].strip("-") or "job"


def _now() -> dt.datetime:
    return dt.datetime.now()


def record_path(slug: str) -> Path:
    return oneoff_home() / "records" / f"{slug}.json"


def scratch_dir(slug: str) -> Path:
    return oneoff_home() / "scratch" / slug


def read_record(slug: str) -> dict | None:
    try:
        return json.loads(record_path(slug).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_record(rec: dict) -> None:
    p = record_path(rec["slug"])
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def all_records() -> list[dict]:
    d = oneoff_home() / "records"
    out = []
    for f in sorted(d.glob("oneoff-*.json")) if d.is_dir() else []:
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def pick_slug(slug: str | None, *, allow_down: bool = False) -> str:
    if slug:
        return slug
    live = [r["slug"] for r in all_records() if r.get("state") != "down"]
    if len(live) == 1:
        return live[0]
    if not live:
        raise OneoffError("No one-off team is up. Start one with: krew-oneoff up FILE")
    raise OneoffError("More than one one-off team is up (" + ", ".join(live) + "). Name one.")


def need_record(slug: str) -> dict:
    rec = read_record(slug)
    if not rec or not slug.startswith("oneoff-") or not rec.get("made_by_oneoff"):
        raise OneoffError(f"Board '{slug}' was not made by krew-oneoff, so nothing is done to it.")
    return rec


# ---------------------------------------------------------------- step 1: up

def card_body(job: dict, part: dict) -> str:
    who = part["role"] or "the role Ada picks"
    lines = [
        f"One-off team: {job['title']}. Part {part['id']}.",
        "", "TASK", part["task"], "", "DONE WHEN", part["done_when"], "",
        "FENCE",
        f"- Write only inside {part['folder']}. Put your written report there as REPORT.md.",
        "- Change nothing in a running install: not ~/krew, ~/.krew, ~/.hermes-krew, ~/.hermes, ~/crissa-1.0.23 or ~/.crissa.",
        "- No outside calls: no network, no package or container fetch. Say nothing aloud.",
        "- If the task cannot be done inside this fence, block the card and say why in plain words.",
    ]
    if part["route"] == "ada":
        lines += ["", "ROUTING", "Ada: this part is yours to assign. Pick the role that fits (" +
                  ", ".join(r for r in ROLES if r != "ada") + ") and assign the card to it; do not do the work on the host."]
    else:
        lines += ["", f"Worker: {who}."]
    return "\n".join(lines)


def up(path: Path, board: Board, out=None) -> str:
    out = out or sys.stdout
    doc = load_file(path)
    job, faults, notes = check(doc)
    if faults:
        raise OneoffError(f"{path} has {len(faults)} fault(s); nothing was made:\n  - " + "\n  - ".join(faults))
    for n in notes:
        print(f"note: {n}", file=out)
    stamp = _now()
    slug = f"oneoff-{stamp:%Y%m%d-%H%M}-{_slug_text(job['title'])}"
    if not board.dry_run and (record_path(slug).exists()):
        slug += f"-{stamp:%S}"
    rc, text = board.run("boards", "create", slug, "--name", f"One-off: {job['title']}"[:80],
                         "--description", "A throwaway team made by krew-oneoff; `krew-oneoff down` archives it.")
    if rc != 0:
        raise OneoffError(f"The board could not be made ({text.strip()[:160]}). Nothing else was done.")
    rec = {"slug": slug, "made_by_oneoff": True, "state": "up", "title": job["title"], "job": job,
           "created": stamp.isoformat(timespec="seconds"), "file": str(path), "tasks": {}, "quiet_made": False,
           "held": {}, "running_since": {}, "timed_out": []}
    if not board.dry_run:
        write_record(rec)          # written first, so a half-made team can still be taken down
        scratch_dir(slug).mkdir(parents=True, exist_ok=True)
    # the announcer: quiet FOR THIS BOARD unless the job asks to be heard
    if not job["announce"]:
        qf = quiet_dir() / slug
        if board.dry_run:
            print(f"would make the quiet file {qf}", file=out)
        else:
            qf.parent.mkdir(parents=True, exist_ok=True)
            qf.write_text(f"made by krew-oneoff for {slug}\n", encoding="utf-8")
            rec["quiet_made"] = True
            write_record(rec)
    prev_ids: list[str] = []
    ids_by_part: list[str] = []
    for i, part in enumerate(job["parts"]):
        for fld in ("folder",):
            if not board.dry_run:
                Path(part[fld]).mkdir(parents=True, exist_ok=True)
        # THE WORKER LIMIT: part i waits for part i-N, so at most N run at once whatever the dispatcher does
        parent = ids_by_part[i - job["workers"]] if i >= job["workers"] else ""
        args = ["create", f"[{part['id']}] {part['task'].splitlines()[0][:90]}", "--body", card_body(job, part),
                "--assignee", part["role"] or "ada", "--workspace", f"dir:{part['folder']}",
                "--created-by", HELD_BY, "--idempotency-key", f"{slug}:{part['id']}", "--json",
                "--max-runtime", f"{max(1, int(job['minutes_per_part']))}m", "--max-retries", "1"]
        if parent:
            args += ["--parent", parent]
        rc, text = board.on(slug, *args)
        if rc != 0:
            raise OneoffError(f"Card for part {part['id']} was not filed ({text.strip()[:160]}). "
                              f"Nothing runs; take the team down with: krew-oneoff down {slug}")
        m = re.search(r"\b(t_[0-9a-f]{8})\b", text)
        tid = m.group(1) if m else (f"(dry-{i + 1})" if board.dry_run else "")
        if not tid:
            raise OneoffError(f"The board did not give back a card id for part {part['id']}. "
                              f"Take the team down with: krew-oneoff down {slug}")
        ids_by_part.append(tid)
        rec["tasks"][part["id"]] = tid
    if not board.dry_run:
        write_record(rec)
    print(f"One-off team {slug} is up: {len(job['parts'])} part(s), {job['workers']} worker(s) at once, "
          f"{job['minutes_per_part']:g} min per part, heat stop {job['heat']['cpu']:g}/{job['heat']['half']:g}/"
          f"{job['heat']['card']:g} C, {'announced aloud' if job['announce'] else 'quiet (nothing spoken)'}.", file=out)
    print(f"Next: krew-oneoff run {slug}", file=out)
    return slug


# ---------------------------------------------------------------- heat

def _cmd_out(env_name: str, default: str, args: list[str]) -> str | None:
    exe = os.environ.get(env_name) or default
    if not (os.path.isabs(exe) and os.access(exe, os.X_OK)) and not shutil.which(exe):
        return None
    try:
        p = subprocess.run([exe, *args], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


def read_heat() -> tuple[dict, list[str]]:
    """({'cpu': C, 'half': C (the hotter CCD), 'card': C} for whatever could be read, plain notes on what could not)."""
    h: dict[str, float] = {}
    notes: list[str] = []
    s = _cmd_out("KREW_ONEOFF_SENSORS", "sensors", [])
    if s is None:
        notes.append("processor heat is not read (no `sensors` command)")
    else:
        m = re.search(r"^Tctl:\s*\+?(-?[\d.]+)", s, re.M)
        if m:
            h["cpu"] = float(m.group(1))
        ccd = [float(x) for x in re.findall(r"^Tccd\d+:\s*\+?(-?[\d.]+)", s, re.M)]
        if ccd:
            h["half"] = max(ccd)
        if "cpu" not in h and "half" not in h:
            notes.append("processor heat is not read (`sensors` showed no Tctl or Tccd line)")
    n = _cmd_out("KREW_ONEOFF_NVIDIA_SMI", "nvidia-smi", ["--query-gpu=temperature.gpu", "--format=csv,noheader"])
    if n is None:
        notes.append("card heat is not read (no `nvidia-smi`)")
    else:
        v = [float(x) for x in re.findall(r"^\s*(\d+(?:\.\d+)?)\s*$", n, re.M)]
        if v:
            h["card"] = max(v)
        else:
            notes.append("card heat is not read (nvidia-smi gave no number)")
    return h, notes


def heat_over(h: dict, limits: dict, margin: float = 0.0) -> str:
    """'' when under every line (minus margin), else the plain reason."""
    names = {"cpu": "processor", "half": "processor half", "card": "card"}
    bad = [f"{names[k]} {h[k]:g} C (line {limits[k] - margin:g} C)" for k in ("cpu", "half", "card")
           if k in h and h[k] >= limits[k] - margin]
    return ", ".join(bad)


# ---------------------------------------------------------------- steps 3: run / watch

def _status(t: dict) -> str:
    return str(t.get("status") or t.get("state") or "").lower()


def _pass(slug: str, rec: dict, board: Board, *, dispatch: bool, out, now: float,
          reader=read_heat) -> dict:
    """One look: heat, time, dispatch, one status line per part. Returns {'done': bool, 'ok': bool}."""
    job = rec["job"]
    rows = board.tasks(slug)
    if rows is None:
        print(f"{slug}: the board did not answer; nothing changed this pass.", file=out)
        return {"done": False, "ok": False}
    by_id = {t.get("id"): t for t in rows}
    held: dict = rec.setdefault("held", {})
    since: dict = rec.setdefault("running_since", {})
    timed: list = rec.setdefault("timed_out", [])
    heat, heat_notes = reader()
    for n in heat_notes:
        if n not in rec.setdefault("heat_noted", []):
            rec["heat_noted"].append(n)
            print(f"note: {n}; the heat stop covers only what is read.", file=out)
    over = heat_over(heat, job["heat"])
    cool = not heat_over(heat, job["heat"], RESUME_MARGIN)
    running = [tid for tid in rec["tasks"].values() if _status(by_id.get(tid, {})) == "running"]
    # heat: hold what runs, wait, resume under the line
    if over:
        for tid in running:
            began = since.pop(tid, now)
            reason = f"Heat stop: {over}. Held by {HELD_BY}; it goes on when the heat is back under the line."
            board.on(slug, "reclaim", tid, "--reason", reason)
            board.on(slug, "block", tid, reason, "--kind", "transient")
            held[tid] = {"at": now, "spent": held.get(tid, {}).get("spent", 0.0) + max(0.0, now - began),
                         "why": over}
        running = []
    elif held and cool:
        for tid in list(held):
            if _status(by_id.get(tid, {})) == "blocked" and tid not in timed:
                board.on(slug, "unblock", tid, "--reason", "Heat is back under the line; the part goes on.")
            spent = held[tid].get("spent", 0.0)
            since[tid] = now - spent          # the held minutes are not counted against the part
            held.pop(tid)
    # time limit: a stuck part is blocked, not retried
    limit = job["minutes_per_part"] * 60
    for tid in list(running):
        began = since.setdefault(tid, now)
        if now - began > limit:
            reason = (f"Time limit: this part has run over {job['minutes_per_part']:g} minutes. "
                      f"Blocked by {HELD_BY}; read the card, then unblock it or let it be.")
            board.on(slug, "reclaim", tid, "--reason", reason)
            board.on(slug, "block", tid, reason, "--kind", "transient")
            timed.append(tid)
            since.pop(tid, None)
            running.remove(tid)
    for tid in list(since):
        if tid not in running:
            since.pop(tid, None)
    # start parts within the worker limit (the parent chain is the second fence)
    ids = list(rec["tasks"].values())
    workers = job["workers"]

    def _eligible(i: int, tid: str) -> bool:
        st = _status(by_id.get(tid, {}))      # a part whose chain parent is done may be waiting to be promoted
        return st == "ready" or (st == "todo" and (i < workers or _status(by_id.get(ids[i - workers], {})) in DONE_STATES))
    ready = [tid for i, tid in enumerate(ids) if _eligible(i, tid)]
    free = job["workers"] - len(running) - len([t for t in held if t in rec["tasks"].values()])
    if dispatch and not over and not held and ready and free > 0:
        board.on(slug, "dispatch", "--max", str(free))
        again = board.tasks(slug)
        if again is not None:
            by_id = {t.get("id"): t for t in again}
            for tid in rec["tasks"].values():
                if _status(by_id.get(tid, {})) == "running":
                    since.setdefault(tid, now)
    elif dispatch and ready and free > 0 and (over or held):
        print(f"{slug}: waiting for the heat before starting {len(ready)} part(s).", file=out)
    # status lines
    terminal = 0
    ok = True
    for part in job["parts"]:
        tid = rec["tasks"].get(part["id"], "")
        st = _status(by_id.get(tid, {})) or "unknown"
        extra = ""
        if tid in held:
            st, extra = "held for heat", f" ({held[tid].get('why', '')})"
        elif tid in timed:
            st, extra = "stopped: time limit", ""
        elif st == "running":
            extra = f" ({int((now - since.get(tid, now)) / 60)} min)"
        print(f"part {part['id']} ({part['role'] or 'ada routes'}): {st}{extra}", file=out)
        if st in DONE_STATES:
            terminal += 1
        elif st in ("blocked", "stopped: time limit") and tid not in held:
            terminal += 1
            ok = False
    hot = f"; heat: {heat_over(heat, job['heat']) or 'under the line'}" if heat else ""
    print(f"{slug}: {terminal} of {len(job['parts'])} part(s) finished or stopped{hot}", file=out)
    return {"done": terminal == len(job["parts"]) and not held, "ok": ok and terminal == len(job["parts"])}


def run_loop(slug: str, board: Board, *, dispatch: bool = True, once: bool = False, interval: float = 30.0,
             max_passes: int = 0, out=None, sleep=time.sleep, clock=time.time, reader=read_heat) -> int:
    out = out or sys.stdout
    rec = need_record(slug)
    if rec.get("state") == "down":
        raise OneoffError(f"{slug} is already down.")
    n = 0
    while True:
        n += 1
        res = _pass(slug, rec, board, dispatch=dispatch, out=out, now=clock(), reader=reader)
        if not board.dry_run:
            rec["state"] = "ran" if dispatch else rec.get("state", "up")
            write_record(rec)
        if board.dry_run or once or res["done"] or (max_passes and n >= max_passes):
            return 0 if res["ok"] or board.dry_run or (once and not res["done"]) else 1
        sleep(interval)


# ---------------------------------------------------------------- step 4: gather

def _hits_for(rec: dict, since: dt.datetime) -> tuple[list[dict], list[dict]]:
    """(refused, would-have-refused) hits from the Parallax gate's log: by card when the line names one, else by
    time and the profiles of this team's parts."""
    roles = {p["role"] or "ada" for p in rec["job"]["parts"]} | {"ada"}
    cards = set(rec["tasks"].values())
    refused, shadow = [], []
    try:
        lines = t0_log().read_text(encoding="utf-8").splitlines()
    except OSError:
        return [], []
    for ln in lines:
        try:
            h = json.loads(ln)
            ts = dt.datetime.fromisoformat(h.get("ts") or "")
        except (ValueError, TypeError):
            continue
        if ts < since or not (h.get("reason") or h.get("event")):
            continue
        card = str(h.get("card") or "")
        if card and card not in cards:
            continue
        if not card and (h.get("profile") or "") not in roles:
            continue
        (refused if h.get("mode") == "enforce" else shadow).append(h)
    return refused, shadow


def gather(slug: str, board: Board, out=None) -> Path:
    out = out or sys.stdout
    rec = need_record(slug)
    job = rec["job"]
    rows = {t.get("id"): t for t in (board.tasks(slug) or [])}
    since = dt.datetime.fromisoformat(rec["created"])
    refused, shadow = _hits_for(rec, since)
    lines = [f"# One-off team report: {job['title']}", "",
             f"Board `{slug}`, made {rec['created']}. Heat stop {job['heat']['cpu']:g} / {job['heat']['half']:g} / "
             f"{job['heat']['card']:g} C; {job['workers']} worker(s) at once; {job['minutes_per_part']:g} min per part.", ""]
    failed = []
    for part in job["parts"]:
        tid = rec["tasks"].get(part["id"], "")
        t = rows.get(tid, {})
        st = _status(t) or "unknown"
        rc, shown = board.on(slug, "show", tid, "--json") if tid else (1, "")
        detail: dict = {}
        if rc == 0 and not board.dry_run:
            try:
                d = json.loads(shown[shown.index("{"):])
                detail = d.get("task", d) if isinstance(d, dict) else {}
            except ValueError:
                detail = {}
        result = str(detail.get("result") or detail.get("summary") or t.get("result") or "").strip()
        why = str(detail.get("block_reason") or detail.get("blocked_reason") or t.get("block_reason") or "").strip()
        if tid in rec.get("timed_out", []):
            why = why or "Stopped at the time limit."
        who = detail.get("assignee") or t.get("assignee") or part["role"] or "ada"
        lines += [f"## Part {part['id']} ({who}): {st}", f"Task: {part['task']}", f"Done when: {part['done_when']}",
                  f"Folder: {part['folder']}"]
        report = Path(part["folder"]) / "REPORT.md"
        if report.is_file():
            lines.append(f"Written report: {report}")
        if result:
            lines += ["", "Result:", result]
        if st not in DONE_STATES:
            failed.append((part["id"], st, why))
            lines += ["", f"NOT FINISHED ({st})" + (f": {why}" if why else "") + "."]
        lines.append("")
    lines += ["## What failed", ""]
    lines += [f"- Part {i}: {s}" + (f" ({w})" if w else "") for i, s, w in failed] or ["- Nothing failed."]
    lines += ["", "## What the Parallax gate refused", ""]
    if refused:
        lines += [f"- {h.get('ts')} {h.get('profile', '')}: {h.get('reason', h.get('event', ''))} "
                  f"({h.get('tool', '')})" for h in refused]
    else:
        lines.append("- Nothing was refused (enforce mode).")
    if shadow:
        lines += ["", "Would have been refused (the gate is in shadow mode for these):", ""]
        lines += [f"- {h.get('ts')} {h.get('profile', '')}: {h.get('reason', h.get('event', ''))}" for h in shadow]
    lines += ["", "Hits are matched to this team by card where the log names one, otherwise by time and profile "
              f"({t0_log()})."]
    d = report_dir()
    d.mkdir(parents=True, exist_ok=True)
    page = d / f"{slug}.md"
    tmp = page.with_name(page.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, page)
    print(f"Report: {page}", file=out)
    return page


# ---------------------------------------------------------------- step 5: down

def down(slug: str, board: Board, out=None) -> int:
    out = out or sys.stdout
    rec = need_record(slug)          # refuses a board it did not make
    if rec.get("state") == "down":
        print(f"{slug} is already down. Nothing to do.", file=out)
        return 0
    if board.dry_run:
        board.run("boards", "rm", slug)
        print(f"would remove the quiet file {quiet_dir() / slug} and the scratch {scratch_dir(slug)}", file=out)
        return 0
    rc, text = board.run("boards", "rm", slug)          # archives (the default), never --delete
    gone = rc != 0 and re.search(r"not found|no such|unknown board|does not exist", text, re.I)
    if rc != 0 and not gone:
        print(f"The board could not be archived ({text.strip()[:160]}); nothing else was removed. Run down again.", file=out)
        return 1
    if rec.get("quiet_made"):
        try:
            (quiet_dir() / slug).unlink()
        except FileNotFoundError:
            pass
    shutil.rmtree(scratch_dir(slug), ignore_errors=True)
    rec["state"] = "down"
    rec["down_at"] = _now().isoformat(timespec="seconds")
    write_record(rec)
    print(f"{slug} is down: board archived, quiet setting and scratch removed. Reports are kept in {report_dir()}.", file=out)
    return 0
