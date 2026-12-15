#!/usr/bin/env python3
"""Krew's controlled Hermes update: the check at Krew's start, the box's question, and the one pull routine.

    python3 scripts/krew-hermes-update.py check  [--hermes DIR] [--json] [--write-status] [--strict]
    python3 scripts/krew-hermes-update.py pull   [--hermes DIR] [--yes] [--json] [--restart-unit U] [--target ID]
    python3 scripts/krew-hermes-update.py snooze [--days N]          ("Not now" in the box)
    python3 scripts/krew-hermes-update.py candidate --hermes DIR [--commit REV] [--from ENTRY] [--out DIR] [--python PY] [--no-tests]
                                                    (THE MAKER'S command, see scripts/krew_hermes_candidate.py)

WHY (the owner 2026-12-12): Hermes's own dashboard has an Update key that runs `hermes update`, which moves the
checkout off the version Krew's patches were proved on. Krew checks the installed Hermes when it starts and offers
only Hermes versions on ITS OWN tested list (config/hermes-tested.json), behind an "update available: pull update?"
box. Patch 230 turns the dashboard's own key off (KREW_UPDATES_MANAGED=0 gives it back).

THE CHECK makes NO network call: it reads the installed checkout (git, local) and the tested list that ships in Krew.
It says one of
    current   the checkout is on the tested version Krew recommends
    update    the checkout is on an older listed version and a newer listed one exists (from, to)
    off-list  the checkout is on a commit that is not on the list (moved by hand, by `hermes update`, or by the
              dashboard's Update key): "put back the tested version"
    unknown   no Hermes checkout was found (nothing to compare)
and never stops Krew from starting: it exits 0 whatever it finds (--strict: 1 off-list, 2 update).

THE PULL is the only step that reaches the network: a git fetch of the listed Hermes repo at the listed commit
(skipped when that commit is already on this machine). One routine, each step named in its result:
    save      the old state is noted (commit, branch); the old commit is held by refs/krew/rescue-<time>
    revert    krew's patches come out (an install that is on a listed commit)
    stash     any other edit to Hermes's files is saved with `git stash` (listed, never thrown away)
    fetch     git fetch <repo> <commit>  (the one network step)
    checkout  the listed commit
    patches   the listed version's patch series is applied, read back from the tree
    test      Krew's own post-update test (each patch's own tests under Hermes's python; skipped, saying why, when
              Hermes's python is not found or no patch declares one)
    restart   only the units you name with --restart-unit; a unit that does not come back fails the step
    lookup    LAST: the re-read of the Hermes docs in Crissa's lookup (POST /v1/refresh {"source": "krew"} on the
              knowledge lane); skipped with a plain line when the lane is not running
Any step before `lookup` that fails puts the old state back (checkout, patches, stash) and names the step. A lookup
that is down never undoes a good update: the result says "done, lookup not refreshed".

--target ID names any listed entry to move to (default: the recommended one); `pull` also moves back to an older
listed entry, the old patches coming out by the pin of the commit the checkout is at.

The notice is on by default. Off: KREW_HERMES_UPDATE=0, or the file $KREW_HOME/hermes-update-notice.off (the Control
Panel's Off key on the tile). The check still reports; only the question is withheld. `pull` by hand still works.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
KREW = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import krew_hermes as KH  # noqa: E402  where Hermes lives

TESTED_FILE = KREW / "config" / "hermes-tested.json"
STATUS_NAME = "krew-hermes-update.json"        # under $KREW_HOME/run-status/ : what the panel tile reads
SNOOZE_NAME = "hermes-update.json"             # under $KREW_HOME : "Not now"
OFF_NAME = "hermes-update-notice.off"          # under $KREW_HOME : the notice's off switch (the panel's Off key)
LAST_NAME = "hermes-update-last.json"          # under $KREW_HOME : the last pull's receipt
SNOOZE_DAYS = 1.0
LOOKUP_URL = "http://127.0.0.1:8227/v1/refresh"

_KP = None


def krew_patch():
    """scripts/krew-patch.py loaded by path (its name has a hyphen)."""
    global _KP
    if _KP is None:
        spec = importlib.util.spec_from_file_location("krew_patch_for_update", HERE / "krew-patch.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _KP = m
    return _KP


def krew_home() -> Path:
    return Path(os.path.expanduser(os.environ.get("KREW_HOME") or "~/.krew"))


# ---------------------------------------------------------------------------------------------- the tested list

def load_list(path: Path | None = None) -> dict:
    d = json.loads((path or Path(os.environ.get("KREW_HERMES_TESTED") or TESTED_FILE)).read_text(encoding="utf-8"))
    if not isinstance(d.get("entries"), list) or not d["entries"]:
        raise ValueError("the tested list has no entries")
    return d


def recommended(lst: dict) -> dict:
    want = lst.get("recommended")
    for e in lst["entries"]:
        if e["id"] == want:
            return e
    return lst["entries"][-1]


def entry_for(lst: dict, commit: str) -> dict | None:
    for e in lst["entries"]:
        if e["commit"] == commit:
            return e
    return None


def pin_of(entry: dict) -> dict:
    return json.loads((KREW / entry["pin_file"]).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------- the checkout (local reads)

def _git(d: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(d), *args], capture_output=True, text=True)


def read_tree(d: Path) -> dict:
    """What is installed, read from the checkout with git alone (no network). {"found": False} when it is not one."""
    out = {"found": False, "dir": str(d), "head": "", "describe": "", "version": "", "branch": "", "changed": 0}
    if not d.is_dir() or _git(d, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return out
    head = _git(d, "rev-parse", "HEAD").stdout.strip()
    if not head:
        return out
    out.update(found=True, head=head,
               describe=_git(d, "describe", "--tags", "--always").stdout.strip() or head[:12],
               branch=_git(d, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip(),
               changed=len(_git(d, "status", "--porcelain", "--untracked-files=no").stdout.splitlines()))
    for rel, rx in (("pyproject.toml", r'^version\s*=\s*"([^"]+)"'),):
        try:
            m = re.search(rx, (d / rel).read_text(encoding="utf-8"), re.M)
        except OSError:
            m = None
        if m:
            out["version"] = m.group(1)
            break
    return out


def uncovered(d: Path, lst: dict, head: str) -> dict:
    """Edits of the person's own in the installed Hermes that no Krew patch carries (local reads only).
    files   changed tracked files no patch of the checkout's series touches (all of them when the commit is off the list)
    beyond  changed files a patch does touch whose bytes are not what the series leaves
    The pull saves both with `git stash` before it moves anything (a fitted series is taken out first, so only the person's own
    edits are stashed)."""
    out = {"files": [], "beyond": [], "known_series": False}
    changed = [ln[3:].split(" -> ")[-1].strip().strip('"') for ln in _git(d, "status", "--porcelain", "--untracked-files=no").stdout.splitlines()
               if ln.strip()]
    if not changed:
        return out
    here = entry_for(lst, head)
    if here is None:
        out["files"] = sorted(changed)
        return out
    kp = krew_patch()
    p = pin_of(here)
    touched: set[str] = set()
    for e in p["patches"]:
        ns = subprocess.run(["git", "apply", "--numstat", str(KREW / "patches" / e["file"])], capture_output=True, text=True, cwd=str(d))
        touched |= {ln.split("\t", 2)[2] for ln in ns.stdout.splitlines() if ln.count("\t") >= 2}
    out["known_series"] = True
    out["files"] = sorted(f for f in changed if f not in touched)
    tr = kp.in_tree(d, p)
    if not tr["error"]:
        out["beyond"] = sorted(f for f in changed if f in touched and f in tr["files_bad"])
    return out


def uncovered_words(u: dict, d: Path) -> str:
    names = u["files"] + u["beyond"]
    if not names:
        return ""
    shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    return (f"{len(names)} edit(s) of yours that no Krew patch carries: {shown}. The pull saves them first (git stash, in {d}); "
            f"to get them back afterwards: git -C {d} stash list, then git -C {d} stash apply <the entry named 'krew-hermes-update ...'>.")


def switch_on() -> bool:
    if os.environ.get("KREW_HERMES_UPDATE", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    return not (krew_home() / OFF_NAME).exists()


def _snoozed(to_commit: str, now: float) -> bool:
    try:
        s = json.loads((krew_home() / SNOOZE_NAME).read_text(encoding="utf-8")).get("snoozed") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return (s.get("to") == to_commit or to_commit in (s.get("all") or [])) and float(s.get("until") or 0) > now


# ---------------------------------------------------------------------------------------------- the words of the box

def box_words(state: str, frm: str, to: dict, unc: str = "") -> dict:
    """The box: few words, the detail in the hover. No word here names Crissa as a person."""
    if state == "unpatched":
        return {"question": "Krew's patches are not fitted to this Hermes: fit them?", "yes": "Yes", "not_now": "Not now",
                "hover": ("This Hermes is a version Krew has tested, but Krew's patches for it are not on it. Yes: Krew "
                          "fits its patches for this same version (no version change, no download), reads them back "
                          "from the files, runs its own test and refreshes the Hermes pages Crissa's lookup reads. "
                          "Any edit of yours to Hermes's files is saved first (git stash) and listed. If any step fails, "
                          "the old state is put back and the step is named." + ((" " + unc) if unc else "")),
                "headline": f"Hermes {frm} is on the tested list, Krew's patches not fitted: {to}"}
    detail = (f"Krew has tested Hermes {to['version']}. Yes: Krew takes its patches off, fetches {to['commit'][:12]} "
              f"from {to.get('repo', 'the Hermes repository')}, puts its patches back, runs its own test and "
              "refreshes the Hermes pages Crissa's lookup reads. That fetch is the only step that uses the network; "
              "nothing else is downloaded. If any step fails, the old state is put back and the step is named. "
              "Any edit of yours to Hermes's files is saved first (git stash) and listed.")
    detail += (" " + unc) if unc else ""
    if state == "update":
        return {"question": "Hermes update available: pull update?", "yes": "Yes", "not_now": "Not now",
                "hover": detail, "headline": f"Hermes {frm} -> {to['version']} is on the tested list: pull update?"}
    return {"question": "This Hermes is not a tested version: put back the tested version?", "yes": "Yes",
            "not_now": "Not now", "hover": detail,
            "headline": f"Hermes {frm} is not on the tested list: put back {to['version']}?"}


def evaluate(d: Path, lst: dict | None = None, *, now: float | None = None) -> dict:
    """The check. Never raises: a problem is a state."""
    now = time.time() if now is None else now
    res = {"state": "unknown", "level": "warn", "headline": "", "installed": {}, "target": {}, "from": "", "to": "",
           "patches": "", "notice": None, "notice_on": switch_on(), "dir": str(d), "checked": now,
           "what_to_do": ""}
    try:
        lst = lst or load_list()
        tgt = recommended(lst)
        res["target"] = {"id": tgt["id"], "version": tgt["version"], "commit": tgt["commit"]}
        res["to"] = tgt["version"]
        t = read_tree(d)
        res["installed"] = t
        if not t["found"]:
            res.update(headline=f"no Hermes checkout found at {d}: nothing to compare",
                       what_to_do="Install Hermes at the tested version: python3 scripts/krew-install.py init")
            return res
        here = entry_for(lst, t["head"])
        label = here["version"] if here else t["describe"]       # pyproject's version can be a placeholder (0.0.0)
        res["from"] = label
        try:
            res["uncovered"] = uncovered(d, lst, t["head"])
        except Exception:  # noqa: BLE001 - a read that fails is said by omission, never fatal
            res["uncovered"] = {"files": [], "beyond": [], "known_series": False}
        unc = uncovered_words(res["uncovered"], d)
        if here is None:
            res.update(state="off-list", level="warn",
                       what_to_do=("This checkout is on a version Krew has not tested (moved by hand, by `hermes "
                                   "update` or by the dashboard's Update key). Put back the tested version: "
                                   "`python3 scripts/krew-hermes-update.py pull --yes` (your edits are saved first)."))
        elif here["id"] != tgt["id"] and lst["entries"].index(here) < lst["entries"].index(tgt):
            res.update(state="update", level="warn",
                       what_to_do="A newer tested version is on the list: `python3 scripts/krew-hermes-update.py pull --yes`.")
        else:
            res.update(state="current", level="ok", what_to_do="Nothing to do.")
            ahead = here["id"] != tgt["id"] and lst["entries"].index(here) > lst["entries"].index(tgt)
            try:                                         # the patches the tree carries (a local read, a scratch index)
                kp = krew_patch()
                p = pin_of(here)
                tr = kp.in_tree(d, p)
                n = len(tr["applied"]) if not tr["error"] else -1
                total = len(p["patches"])
                res["patches"] = (f"{n} of {total} patches in the tree" if n >= 0 else "not read: " + tr["error"][:120])
                if 0 <= n < total:
                    # a listed commit with its patches not (all) fitted is NOT current
                    res.update(state="unpatched", level="warn", patches_fitted=n, patches_total=total,
                               what_to_do=("Krew's patches are not all on this checkout: `python3 scripts/krew-hermes-update.py "
                                           "pull --yes` fits them (same version, no download)."))
                    res["_n"] = (n, total)
            except Exception as e:  # noqa: BLE001 - a read that fails is said, never fatal
                res["patches"] = f"not read: {type(e).__name__}"
            if res["state"] == "current" and ahead:
                res["ahead"] = True
                res["what_to_do"] = (f"Nothing to do. Krew recommends {tgt['version']}; this newer listed version is "
                                     "kept, no step down is offered.")
        if res["state"] == "current":
            res["headline"] = (f"Hermes {label} is a tested version, newer than the recommended {tgt['version']}; no step down "
                               "is offered" if res.get("ahead") else f"Hermes {label} is the tested version") \
                + (f" ({res['patches']})" if res["patches"] else "")
        else:
            if res["state"] == "unpatched":
                n, total = res.pop("_n")
                words = box_words("unpatched", label, f"{n} of {total}", unc)
            else:
                words = box_words(res["state"], label, tgt, unc)
            if unc:
                res["what_to_do"] += " " + unc
            res["headline"] = words["headline"]
            if res["notice_on"] and not _snoozed(here["commit"] if res["state"] == "unpatched" else tgt["commit"], now):
                res["notice"] = {k: words[k] for k in ("question", "yes", "not_now", "hover")}
        return res
    except Exception as e:  # noqa: BLE001 - the check never stops Krew's start
        res.update(state="unknown", level="warn", headline=f"update check could not read its inputs: {type(e).__name__}: {e}"[:220])
        return res


def status_path() -> Path:
    return krew_home() / "run-status" / STATUS_NAME


def write_status(res: dict) -> Path:
    """What the panel tile reads (level + headline + epoch) and the box reads (notice)."""
    p = status_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    body = {"level": res["level"], "headline": res["headline"], "epoch": int(res.get("checked") or time.time()),
            "state": res["state"], "from": res["from"], "to": res["to"], "notice": res["notice"],
            "what_to_do": res["what_to_do"]}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def cmd_snooze(days: float, lst: dict | None = None) -> Path:
    lst = lst or load_list()
    p = krew_home() / SNOOZE_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"snoozed": {"to": recommended(lst)["commit"], "all": [e["commit"] for e in lst["entries"]], "until": time.time() + days * 86400}}) + "\n",
                 encoding="utf-8")
    return p


# ---------------------------------------------------------------------------------------------- the pull routine

class StepFailed(Exception):
    pass


def refresh_lookup(url: str = LOOKUP_URL, timeout: float = 8.0) -> tuple[str, str]:
    """(status, line). status: ok | skipped | warn. Her lookup's own re-read runs on its own time after the POST."""
    req = urllib.request.Request(url, data=json.dumps({"source": "krew"}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 - loopback by default
            return "ok", f"the lookup was asked to re-read the Hermes pages (HTTP {r.status})"
    except urllib.error.HTTPError as e:
        return "warn", f"the lookup answered HTTP {e.code}; its Hermes pages were not refreshed"
    except (urllib.error.URLError, OSError) as e:
        why = getattr(e, "reason", e)
        if isinstance(why, TimeoutError) or "timed out" in str(why):
            return "ok", "the lookup was asked to re-read the Hermes pages (it is still working)"
        return "skipped", "the lookup is not running here; its Hermes pages were not refreshed"


def _created_paths(pin: dict) -> list[str]:
    """Files the pin's series creates (the `new file mode` blocks of its patches)."""
    out: list[str] = []
    for e in pin["patches"]:
        text = (KREW / "patches" / e["file"]).read_text(encoding="utf-8", errors="replace")
        out += re.findall(r"^diff --git a/(\S+) b/\S+\nnew file mode", text, re.M)
    return out


def _move_aside(d: Path, pin: dict, to: Path) -> list[tuple[str, str]]:
    """An untracked file at a path the series creates (a stash leaves such files behind) would stop the series
    from applying. It is MOVED into `to`, never deleted; the list says where each went."""
    moved = []
    for rel in _created_paths(pin):
        f = d / rel
        if f.is_file() and _git(d, "ls-files", "--error-unmatch", rel).returncode != 0:
            dst = to / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(f, dst)
            moved.append((rel, str(dst)))
    return moved


def _systemctl(*a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *a], capture_output=True, text=True)


def _run_patch_tests(d: Path, pin: dict) -> tuple[bool, str]:
    kp = krew_patch()
    tests = [t for e in pin["patches"] for t in (e.get("tests") or [])]
    if not tests:
        return True, "skipped: no patch declares a test"
    try:
        py = KH.runtime_python()
    except RuntimeError as e:
        return True, f"skipped: Hermes's python was not found ({str(e)[:100]})"
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode != 0:
        return True, "skipped: Hermes's python has no pytest (the read-back of the patches from the tree still ran)"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = kp.cmd_test(d, pin, py, [])
    tail = buf.getvalue().strip().splitlines()[-1:] or [""]
    return rc == 0, tail[0][:200]


def target_entry(lst: dict, target_id: str | None) -> dict:
    """The entry a pull goes to: the one named (--target, any listed entry), else the recommended one."""
    if not target_id:
        return recommended(lst)
    for e in lst["entries"]:
        if target_id in (e["id"], e["version"]):
            return e
    raise ValueError(f"{target_id} is not on the tested list (it has: {', '.join(e['id'] for e in lst['entries'])})")


def pull(d: Path, *, lst: dict | None = None, yes: bool = False, remote: str | None = None, target_id: str | None = None,
         refresh=refresh_lookup, patch_tests=_run_patch_tests, restart_units: tuple[str, ...] = (),
         systemctl=_systemctl, now: float | None = None) -> dict:
    """The one routine. Returns {"ok", "done", "failed_step", "steps": [{"step","ok","detail"}], "note"}."""
    kp = krew_patch()
    lst = lst or load_list()
    tgt = target_entry(lst, target_id)
    tpin = pin_of(tgt)
    steps: list[dict] = []
    result = {"ok": False, "done": False, "failed_step": "", "steps": steps, "note": "", "target": tgt["version"]}

    def step(name: str, ok: bool, detail: str = "") -> None:
        steps.append({"step": name, "ok": ok, "detail": detail})

    if yes and (os.environ.get("HERMES_KANBAN_TASK") or "").strip() and os.environ.get("KREW_HERMES_UPDATE_CREW_GUARD", "1") != "0":
        # The old routine's 09-26 lesson: a kanban worker ran the update from a card, replaced the launcher and the environment
        # and restarted the gateways onto a Hermes that refused them. The tree is the dispatcher itself: moving it is a person's
        # act. A plan (no --yes) and `check` stay free. Kill: KREW_HERMES_UPDATE_CREW_GUARD=0.
        step("guard", False, f"refused from a kanban worker ({os.environ['HERMES_KANBAN_TASK']}): the Hermes checkout is the dispatcher, "
                             "so a version move is a person's act. Block the card with --kind needs_input and say what you measured.")
        result["failed_step"] = "guard"
        return result
    t = read_tree(d)
    if not t["found"]:
        step("save", False, f"{d} is not a Hermes checkout; nothing was changed")
        result["failed_step"] = "save"
        return result
    here = entry_for(lst, t["head"])
    fit = False
    if here is not None and not target_id and lst["entries"].index(here) >= lst["entries"].index(tgt):
        # a listed commit that is the recommended one or newer: no version move. Fit the patches when they are not (all) on it, else nothing to do.
        # (this also keeps a newer listed entry from being stepped down to the recommended older one)
        n_fit = len(krew_patch().in_tree(d, pin_of(here)).get("applied") or [])
        if n_fit == len(pin_of(here)["patches"]):
            step("save", True, f"already on the tested version {here['version']} with its patches fitted; nothing to pull")
            result.update(ok=True, done=True, note="nothing to do")
            return result
        tgt, tpin, fit = here, pin_of(here), True
        result["target"] = tgt["version"]
        if 0 < n_fit:
            step("save", False, f"{n_fit} of {len(tpin['patches'])} of Krew's patches are on this checkout (part-fitted); "
                                f"nothing was changed. Take them out first: python3 scripts/krew-patch.py revert")
            result["failed_step"] = "save"
            return result
    elif t["head"] == tgt["commit"]:
        step("save", True, f"already on the tested version {tgt['version']}; nothing to pull")
        result.update(ok=True, done=True, note="nothing to do")
        return result
    if not yes:
        step("plan", True, (f"would fit Krew's {len(tpin['patches'])} patches to Hermes {tgt['version']} (no version move); run again with --yes"
                            if fit else "") or f"would put Hermes {t['describe']} ({t['head'][:12]}) back on the tested "
                           f"{tgt['version']} ({tgt['commit'][:12]}); run again with --yes")
        result["ok"] = True
        return result

    ts = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    old_head, old_branch = t["head"], t["branch"]
    old_entry = entry_for(lst, old_head)
    old_pin = pin_of(old_entry) if old_entry else None
    state = {"reverted": False, "stash": "", "checked_out": False, "moved": [], "new_applied": False}

    def sh(*a: str) -> subprocess.CompletedProcess:
        return _git(d, *a)

    def quiet(fn, *a):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                rc = fn(*a)
            except SystemExit as e:                      # krew-patch's Refuse
                rc, buf = 1, io.StringIO(str(e))
        return rc, buf.getvalue().strip()

    def rollback() -> list[str]:
        said = []
        if state["new_applied"]:                         # the new series comes out before the old commit comes back
            rc, out = quiet(kp.cmd_revert, d, tpin)
            said.append("new patches taken out" if rc == 0 else f"new patches NOT taken out: {out[-100:]}")
        if state["checked_out"] or sh("rev-parse", "HEAD").stdout.strip() != old_head:
            sh("checkout", "-q", "--force", "--detach", old_head)
            if old_branch:
                sh("checkout", "-q", old_branch)
            said.append(f"checkout back on {old_head[:12]}")
        for rel, dst in state["moved"]:                   # the series' own leftovers go where they were
            with contextlib.suppress(OSError):
                if not (d / rel).exists():
                    os.replace(dst, d / rel)
            said.append(f"{rel} put back") if (d / rel).exists() else None
        with contextlib.suppress(Exception):
            kp.write_state(d, {})                        # the new series' record goes with the new series
        if state["reverted"] and old_pin:
            rc, out = quiet(kp.cmd_apply, d, old_pin)
            said.append("old patches back" if rc == 0 else f"old patches NOT back: {out[-120:]}")
        if state["stash"]:
            r = sh("stash", "apply", state["stash"])
            said.append("your edits back" if r.returncode == 0 else f"your edits kept in git stash ({state['stash'][:10]}): {r.stderr.strip()[:100]}")
        return said

    def fail(name: str, why: str) -> dict:
        step(name, False, why)
        back = rollback()
        step("rollback", True, "; ".join(back) or "nothing to put back")
        result["failed_step"] = name
        _receipt(result)
        return result

    # save
    sh("update-ref", f"refs/krew/rescue-{ts}", old_head)
    step("save", True, f"was {t['describe']} at {old_head[:12]}" + (f" on {old_branch}" if old_branch else "")
         + f"; held by refs/krew/rescue-{ts}")
    # revert
    if old_pin and (kp.read_state(d).get("applied") or kp.in_tree(d, old_pin).get("applied")):
        rc, out = quiet(kp.cmd_revert, d, old_pin)
        if rc != 0:
            return fail("revert", out[-200:])
        state["reverted"] = True
        step("revert", True, f"{len(old_pin['patches'])} patches taken out")
    else:
        step("revert", True, "no Krew patches on this checkout")
    # stash
    if sh("status", "--porcelain", "--untracked-files=no").stdout.strip():
        r = sh("stash", "push", "-m", f"krew-hermes-update {ts}")
        sha = sh("rev-parse", "-q", "--verify", "refs/stash").stdout.strip()
        if r.returncode != 0 or not sha:
            return fail("stash", (r.stderr or r.stdout).strip()[:200])
        state["stash"] = sha
        names = sh("stash", "show", "--name-only", sha).stdout.split()
        step("stash", True, f"{len(names)} edited file(s) saved (git stash {sha[:10]}): {', '.join(names[:6])}"
                            f"; to get them back: git -C {d} stash apply {sha[:10]}")
        result["stash"] = {"sha": sha, "files": names}
    else:
        step("stash", True, "no other edits")
    # fetch
    have = sh("cat-file", "-e", tgt["commit"] + "^{commit}").returncode == 0
    src = remote or os.environ.get("KREW_HERMES_REMOTE") or tgt.get("repo") or "origin"
    if have:
        step("fetch", True, f"{tgt['commit'][:12]} is already on this machine; no network used")
    else:
        r = sh("fetch", "--no-tags", "--quiet", src, tgt["commit"])
        if r.returncode != 0:
            return fail("fetch", f"git fetch {src} {tgt['commit'][:12]} failed: {(r.stderr or r.stdout).strip()[:160]}")
        step("fetch", True, f"fetched {tgt['commit'][:12]} from {src} (the one network step)")
    # checkout
    if t["head"] == tgt["commit"]:
        step("checkout", True, f"Hermes {tgt['version']} at {tgt['commit'][:12]}: already there, no version move")
    else:
        r = sh("checkout", "-q", "--detach", tgt["commit"])
        if r.returncode != 0:
            return fail("checkout", (r.stderr or r.stdout).strip()[:200])
        state["checked_out"] = True
        step("checkout", True, f"Hermes {tgt['version']} at {tgt['commit'][:12]}")
    # patches (applied, then read back from the tree)
    aside = (d / ".git" / f"krew-rescue-{ts}") if (d / ".git").is_dir() else krew_home() / f"hermes-rescue-{ts}"
    state["moved"] = _move_aside(d, tpin, aside)
    if state["moved"]:
        step("aside", True, f"{len(state['moved'])} untracked file(s) the patches create were in the way and were moved "
                            f"to {aside}: {', '.join(r for r, _ in state['moved'][:5])}")
    rc, out = quiet(kp.cmd_apply, d, tpin)
    if rc != 0:
        return fail("patches", out[-220:])
    state["new_applied"] = True
    tr = kp.in_tree(d, tpin)
    if tr["error"] or tr["missing"]:
        return fail("patches", f"read back from the tree: missing {tr['missing'][:4]} {tr['error'][:100]}")
    state["new_applied"] = True
    step("patches", True, f"{len(tr['applied'])} of {len(tpin['patches'])} patches applied and read back from the tree")
    # test
    ok, line = patch_tests(d, tpin)
    if not ok:
        return fail("test", line)
    step("test", True, line)
    # restart (only what was named)
    if restart_units:
        for u in restart_units:
            systemctl("restart", u)
        down = [u for u in restart_units if systemctl("is-active", u).stdout.strip() != "active"]
        if down:
            r = fail("restart", f"{', '.join(down)} did not come back on the new version")
            for u in restart_units:
                systemctl("restart", u)
            return r
        step("restart", True, f"{', '.join(restart_units)} restarted and active")
    else:
        step("restart", True, "no unit named; restart Hermes's gateway to load the new version")
    # lookup: last, never undoes a good update
    st, line = refresh()
    step("lookup", st == "ok", line)
    result.update(ok=True, done=True, note=("done" if st == "ok" else f"done, lookup not refreshed ({line})"))
    _receipt(result)
    with contextlib.suppress(Exception):
        write_status(evaluate(d, lst))
    return result


def _receipt(result: dict) -> None:
    with contextlib.suppress(OSError):
        p = krew_home() / LAST_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({**result, "at": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------------------------- command line

def _tree_arg(a) -> Path:
    return Path(os.path.expanduser(a.hermes or os.environ.get("HERMES_TREE") or str(KH.hermes_tree()))).resolve()


def _cmd_candidate(a) -> int:
    import krew_hermes_candidate as KC
    lst = load_list()
    try:
        entry = target_entry(lst, a.from_id)
    except ValueError as e:
        print(f"krew-hermes-update: {e}", file=sys.stderr)
        return 2
    d = Path(os.path.expanduser(a.hermes)).resolve()
    out = Path(os.path.expanduser(a.out)) if a.out else None
    rep = KC.candidate(d, lst=lst, entry=entry, pin=pin_of(entry), commit=a.commit, patches_dir=KREW / "patches",
                       out_dir=out, out_base=KREW / "config" / "drafts", do_tests=not a.no_tests, python=a.python)
    print(json.dumps(rep, indent=2) if a.json else KC.format_report(rep))
    if not rep.get("ok"):
        return 2
    c = rep["counts"]
    clean = not (c["STALE"] or c["TARGET MOVED"] or c["NOT ON DISK"]) and "FAIL" not in rep["patch_tests"] \
        and not any(v.startswith("FAIL") for v in rep["outcall_tests"].values())
    return 0 if clean else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="krew-hermes-update", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--hermes")
    c.add_argument("--json", action="store_true")
    c.add_argument("--write-status", action="store_true", help="write the panel tile's status file under $KREW_HOME/run-status")
    c.add_argument("--strict", action="store_true", help="exit 1 off-list, 2 update available (default: always 0)")
    p = sub.add_parser("pull")
    p.add_argument("--hermes")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--restart-unit", action="append", default=[])
    p.add_argument("--target", help="a tested-list entry id to move to (default: the recommended one)")
    s = sub.add_parser("snooze")
    s.add_argument("--days", type=float, default=SNOOZE_DAYS)
    k = sub.add_parser("candidate", help="the maker's command: try a tested entry's patch series on a checkout at a NEW Hermes commit (no network)")
    k.add_argument("--hermes", required=True, help="a Hermes checkout the maker already has, at (or containing) the new commit")
    k.add_argument("--commit", default="HEAD", help="the new upstream commit in that checkout (default HEAD)")
    k.add_argument("--from", dest="from_id", help="the tested-list entry whose series is tried (default: the recommended one)")
    k.add_argument("--out", help="where the DRAFT entry + pin are written (default config/drafts/<short commit>/)")
    k.add_argument("--python", help="Hermes's python for the patch tests (default: the one Krew's install uses)")
    k.add_argument("--no-tests", action="store_true", help="skip the patch tests")
    k.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "snooze":
        print(f"not now: the box stays quiet for {a.days:g} day(s) ({cmd_snooze(a.days)})")
        with contextlib.suppress(Exception):
            write_status(evaluate(Path(os.environ.get("HERMES_TREE") or KH.hermes_tree())))
        return 0
    if a.cmd == "candidate":
        return _cmd_candidate(a)
    d = _tree_arg(a)
    if a.cmd == "check":
        res = evaluate(d)
        if a.write_status:
            with contextlib.suppress(OSError):
                write_status(res)
        if a.json:
            print(json.dumps(res, indent=2))
        else:
            print({"current": "ON THE LIST AND CURRENT", "update": "AN UPDATE ON THE LIST IS AVAILABLE",
                   "off-list": "OFF THE LIST", "unpatched": "ON THE LIST, PATCHES NOT FITTED", "unknown": "NOT CHECKED"}[res["state"]] + ": " + res["headline"])
            if res["what_to_do"] and res["state"] != "current":
                print("  " + res["what_to_do"])
            if res["notice"]:
                print(f"  box: {res['notice']['question']}  [{res['notice']['yes']}] [{res['notice']['not_now']}]")
        if a.strict:
            return {"off-list": 1, "update": 2, "unpatched": 3}.get(res["state"], 0)
        return 0
    try:
        res = pull(d, yes=a.yes, restart_units=tuple(a.restart_unit), target_id=a.target)
    except ValueError as e:
        print(f"krew-hermes-update: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(res, indent=2))
    else:
        for s_ in res["steps"]:
            mark = "ok  " if s_["ok"] else ("note" if s_["step"] == "lookup" else "FAIL")
            print(f"{mark} {s_['step']:9} {s_['detail']}")
        print(("DONE" + (f": {res['note']}" if res["note"] not in ("", "done") else "")) if res["done"]
              else (f"NOT DONE: step {res['failed_step']} failed; the old state was put back" if res["failed_step"]
                    else "nothing changed (add --yes to pull)"))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
