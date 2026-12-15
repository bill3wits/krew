"""The maker's half of the Hermes update routine (k29 part L6): try Krew's patch series on a NEW Hermes commit.

    python3 scripts/krew-hermes-update.py candidate --hermes <a checkout at the new upstream commit> [--commit REV]
                                                     [--from ENTRY] [--out DIR] [--python PY] [--no-tests]

It works on a checkout the maker already has and makes NO network call (every git read runs with GIT_NO_LAZY_FETCH=1, so
a blob a partial clone does not hold is reported "NOT ON DISK", never fetched). The checkout itself is only read: the
patches are tried in a scratch index and a scratch object folder.

Per patch, in series order (each patch that applies is laid on the scratch index before the next is tried):
    APPLIES           every file diff applies, the file it lands on is a file the code really uses
    STALE             a hunk no longer fits: the hunks are named, with the upstream commit that last changed those lines
    NO LONGER NEEDED  the patch's change is already in the tree (it reverse-applies): drop it, say so in `retired`
    TARGET MOVED      the file the patch touches is gone (where it went), or is a DEAD COPY (a twin of it is the one the
                      code imports or runs), or is a deprecated SHIM, or the patch adds an import of a shim
How a landing on a dead file is caught (the part L2 trap: a patch applied cleanly to tools/bot_desktop/launcher.sh, an
identical stale copy Hermes does not run, while the live one moved to bots/desktop/): every file a patch touches is
looked up in the candidate tree for (a) a SHIM shape (a small file whose text says it moved / is deprecated / re-exports),
and (b) a TWIN: another file with the same name and near-identical text. When there is a twin, the file and its twin are
each counted by who REFERENCES them (their path, and for Python their dotted module name, in files other than tests and
docs). A file with no reference whose twin has some is a dead copy. For the added lines of a Python patch, every module it
imports that resolves to a shim in the candidate is named.

Then Krew's outcall test files, the five outcall switches (is each key still read by the candidate?), the list of hosts
the candidate's code names that the recorded version did not, and each applied patch's own tests under Hermes's python
(skipped, saying why, when none is found). A DRAFT entry + pin file are written under --out (default config/drafts/<short>/);
`recommended` and the tested list are never touched.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

KREW = Path(__file__).resolve().parent.parent
PATCHES = KREW / "patches"
NOT_ON_DISK = "NOT ON DISK"
SHIM_RX = re.compile(r"deprecat|has moved|have moved|moved to|re-?export|compat(?:ibility)? shim|sys\.modules\[__name__\]", re.I)
LOOPBACK = ("localhost", "127.0.0.1", "0.0.0.0", "::1", "example.com", "example.org", "example.net")
# The settings and variables Krew's no-outcall default relies on (part L8: five patches became these). A candidate that no
# longer reads one of them would phone out again with no patch to blame.
SWITCH_KEYS = (("network.outcalls", r"outcalls"), ("model_catalog.enabled", r"model_catalog"), ("updates.check", r"updates"),
               ("plugins.auto_update_check_hours", r"auto_update_check_hours"),
               ("security.allow_lazy_installs", r"allow_lazy_installs"),
               ("HERMES_MANAGED_DIR", r"HERMES_MANAGED_DIR"), ("HERMES_DISABLE_LAZY_INSTALLS", r"HERMES_DISABLE_LAZY_INSTALLS"))
VERDICTS = ("APPLIES", "STALE", "NO LONGER NEEDED", "TARGET MOVED", NOT_ON_DISK)


def _env(extra: dict | None = None) -> dict:
    e = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
    e.update(extra or {})
    return e


def git(d: Path, *args: str, inp: bytes | None = None, env: dict | None = None, timeout: int = 180) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(d), *args], input=inp, capture_output=True, env=_env(env), timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, b"", b"timed out")


def _out(r: subprocess.CompletedProcess) -> str:
    return r.stdout.decode("utf-8", "replace")


# ------------------------------------------------------------------------------------------------ reading a patch

def split_patch(text: str) -> list[dict]:
    """The file diffs of a patch: [{"path", "old", "new", "kind": modify|new|delete|rename, "header", "hunks": [text], "text"}]."""
    parts = re.split(r"(?m)^(?=diff --git )", text)
    out = []
    for part in parts:
        if not part.startswith("diff --git "):
            continue
        m = re.match(r"diff --git a/(\S+) b/(\S+)", part)
        if not m:
            continue
        first = re.search(r"(?m)^@@ ", part)
        header = part[:first.start()] if first else part
        body = part[first.start():] if first else ""
        hunks = [h for h in re.split(r"(?m)^(?=@@ )", body) if h.startswith("@@ ")]
        kind = "new" if re.search(r"(?m)^new file mode", header) else "delete" if re.search(r"(?m)^deleted file mode", header) \
            else "rename" if re.search(r"(?m)^rename from ", header) else "modify"
        out.append({"old": m.group(1), "new": m.group(2), "path": m.group(2) if kind != "delete" else m.group(1),
                    "kind": kind, "header": header, "hunks": hunks, "text": part})
    return out


# ------------------------------------------------------------------------------------------------ the scratch index

class Scratch:
    """A scratch index + object folder over the checkout (alternate objects): `apply --cached` never touches the checkout."""

    def __init__(self, d: Path, commit: str):
        self.d, self.commit = d, commit
        self._td = tempfile.TemporaryDirectory(prefix="krew-candidate-")
        td = Path(self._td.name)
        objs = _out(git(d, "rev-parse", "--git-path", "objects")).strip()
        objs = str(d / objs) if objs and not os.path.isabs(objs) else objs
        (td / "objects").mkdir()
        self.env = {"GIT_INDEX_FILE": str(td / "index"), "GIT_OBJECT_DIRECTORY": str(td / "objects"),
                    "GIT_ALTERNATE_OBJECT_DIRECTORIES": objs}
        self.td = td

    def close(self):
        self._td.cleanup()

    def g(self, *a, inp=None, timeout=180):
        return git(self.d, *a, inp=inp, env=self.env, timeout=timeout)

    def read_tree(self) -> str:
        r = self.g("read-tree", self.commit)
        return "" if r.returncode == 0 else r.stderr.decode("utf-8", "replace").strip()[:200]

    def files(self) -> list[str]:
        return [x for x in _out(self.g("ls-files")).split("\n") if x]

    def has(self, path: str) -> bool:
        return bool(_out(self.g("ls-files", "-s", "--", path)).strip())

    def blob(self, path: str, max_bytes: int = 600_000) -> bytes | None:
        """The file as the CURRENT scratch index holds it (None: not there, or its blob is not on disk)."""
        r = self.g("show", f":{path}")
        if r.returncode != 0 or len(r.stdout) > max_bytes:
            return None
        return r.stdout

    def apply(self, patch_text: str, *, check=False, reverse=False) -> tuple[bool, str]:
        pf = self.td / "one.patch"
        pf.write_text(patch_text, encoding="utf-8")
        args = ["apply", "--cached", "--whitespace=nowarn"] + (["--check"] if check else []) + (["-R"] if reverse else [])
        r = self.g(*args, str(pf))
        return r.returncode == 0, r.stderr.decode("utf-8", "replace").strip()[:300]


# ------------------------------------------------------------------------------------------------ dead copy / shim

def looks_like_shim(data: bytes | None) -> bool:
    if data is None:
        return False
    lines = data.decode("utf-8", "replace").splitlines()
    return 0 < len(lines) <= 60 and bool(SHIM_RX.search("\n".join(lines[:60])))


def _module_names(path: str) -> list[str]:
    """The dotted module names a Python file answers to (`tools/toolsets.py` -> tools.toolsets, and `from tools import toolsets`)."""
    if not path.endswith(".py"):
        return []
    mod = path[:-3].replace("/", ".")
    if mod.endswith(".__init__"):
        mod = mod[:-9]
    names = [mod]
    if "." in mod:
        pkg, leaf = mod.rsplit(".", 1)
        names.append(f"from {pkg} import {leaf}")
    return names


def count_refs(sc: Scratch, path: str) -> int:
    """How many files OUTSIDE this file's folder, other than tests, docs, compat tables, CI catalogues, data files and git files, name the file or the folder
    (path, or for Python the dotted module name). A package that only its own copy and a compat table mention is not used."""
    folder = path.rsplit("/", 1)[0] if "/" in path else ""
    pats = [path, *_module_names(path)]
    if folder:
        pats += [folder + "/", folder.replace("/", ".")]
        if "/" in folder:
            pkg, leaf = folder.rsplit("/", 1)
            pats.append(f"from {pkg.replace('/', '.')} import {leaf}")
    seen: set[str] = set()
    for pat in pats:
        r = sc.g("grep", "--cached", "-l", "-F", "-e", pat)
        for f in _out(r).splitlines():
            if f == path or (folder and f.startswith(folder + "/")) or f.startswith(("tests/", "docs/", "website/", ".git")) \
                    or "/compat/" in f or "/ci/" in f or "baseline" in f or f.endswith((".md", ".mdx", ".rst", ".json", ".lock", ".txt")):
                continue
            seen.add(f)
    return len(seen)


def twins_of(sc: Scratch, path: str, files: list[str], data: bytes | None) -> list[str]:
    """Other files with the same name whose text is (near) the same."""
    leaf = path.rsplit("/", 1)[-1]
    out = []
    for f in files:
        if f == path or f.rsplit("/", 1)[-1] != leaf:
            continue
        other = sc.blob(f)
        if other is None or data is None:
            continue
        if other == data or difflib.SequenceMatcher(None, data.decode("utf-8", "replace"), other.decode("utf-8", "replace"),
                                                    autojunk=False).quick_ratio() >= 0.9:
            if other == data or difflib.SequenceMatcher(None, data[:20000].decode("utf-8", "replace"),
                                                        other[:20000].decode("utf-8", "replace"), autojunk=False).ratio() >= 0.9:
                out.append(f)
    return out


def target_problem(sc: Scratch, path: str, files: list[str]) -> str:
    """Why the file a patch lands on is not a file the code uses ("" when it is fine): a shim, or a dead copy."""
    data = sc.blob(path)
    if looks_like_shim(data):
        return f"{path} is a deprecated shim (a small file that says it moved or re-exports); the real code is elsewhere"
    if data is None:
        return ""
    twins = twins_of(sc, path, files, data)
    if not twins:
        return ""
    mine = count_refs(sc, path)
    best = max(((count_refs(sc, t), t) for t in twins), default=(0, ""))
    if mine == 0 and best[0] > 0:
        return (f"{path} is a DEAD COPY: nothing references it, while its twin {best[1]} is referenced by "
                f"{best[0]} file(s); the patch would land on a file the code does not run")
    return ""


def shim_imports(sc: Scratch, added: list[str], files: list[str]) -> list[str]:
    """Modules a patch's added Python lines import that resolve to a shim in the candidate tree."""
    bad = []
    fileset = set(files)
    for ln in added:
        m = re.match(r"\s*(?:from\s+([\w.]+)\s+import\s+([\w, ]+)|import\s+([\w.]+))", ln)
        if not m:
            continue
        mods = []
        if m.group(3):
            mods.append(m.group(3))
        else:
            mods.append(m.group(1))
            mods += [m.group(1) + "." + n.strip() for n in m.group(2).split(",") if n.strip()]
        for mod in mods:
            rel = mod.replace(".", "/")
            for cand in (rel + ".py", rel + "/__init__.py"):
                if cand in fileset and looks_like_shim(sc.blob(cand)):
                    bad.append(f"adds `{ln.strip()[:60]}`: {cand} is a deprecated shim")
                    break
    return sorted(set(bad))


# ------------------------------------------------------------------------------------------------ one patch

def upstream_change(d: Path, base: str, cand: str, path: str, hunk: str) -> str:
    """The upstream commit that last changed the lines a stale hunk expected (or just the file's recent ones)."""
    if git(d, "cat-file", "-e", f"{base}^{{commit}}").returncode != 0:
        return f"base commit {base[:12]} {NOT_ON_DISK} in this checkout: which upstream change was not read"
    lines = [ln[1:].strip() for ln in hunk.splitlines()[1:] if ln[:1] == "-" and len(ln[1:].strip()) >= 12]
    lines += [ln[1:].strip() for ln in hunk.splitlines()[1:] if ln[:1] == " " and len(ln[1:].strip()) >= 12]
    if lines:
        r = git(d, "log", "--format=%h %s", "-n", "2", f"-S{lines[0]}", f"{base}..{cand}", "--", path, timeout=120)
        got = [x for x in _out(r).splitlines() if x.strip()]
        if got:
            return "last changed by " + "; ".join(got[:2])
    r = git(d, "log", "--format=%h %s", "-n", "2", f"{base}..{cand}", "--", path, timeout=120)
    got = [x for x in _out(r).splitlines() if x.strip()]
    return ("the file changed upstream: " + "; ".join(got)) if got else "no upstream commit on this file was found in the range"


_RENAMES: dict[tuple[str, str, str], dict[str, str]] = {}


def renames(d: Path, base: str, cand: str) -> dict[str, str]:
    """{old path: new path} for every rename between the two commits (one `git diff -M`, kept for the run)."""
    key = (str(d), base, cand)
    if key not in _RENAMES:
        m: dict[str, str] = {}
        if git(d, "cat-file", "-e", f"{base}^{{commit}}").returncode == 0:
            r = git(d, "diff", "-M", "--name-status", "--diff-filter=R", base, cand, timeout=300)
            for ln in _out(r).splitlines():
                p = ln.split("\t")
                if len(p) >= 3 and p[0].startswith("R"):
                    m[p[1]] = p[2]
        _RENAMES[key] = m
    return _RENAMES[key]


def where_did_it_go(sc: Scratch, d: Path, base: str, cand: str, path: str, files: list[str]) -> str:
    new = renames(d, base, cand).get(path)
    if new:
        return f"renamed to {new}"
    leaf = path.rsplit("/", 1)[-1]
    same = [f for f in files if f.rsplit("/", 1)[-1] == leaf][:4]
    return ("a file of the same name is at " + ", ".join(same)) if same else "no file of that name in the candidate"


def upstream_header(text: str) -> str:
    m = re.search(r"(?m)^#\s*upstream:\s*(.*)$", text)
    return m.group(1).strip() if m else ""


def superseded_by(d: Path, cand: str, header: str) -> str:
    """`# upstream: superseded by <sha> ...` and that commit is an ancestor of the candidate: Hermes carries the change itself."""
    m = re.search(r"(?:superseded by|merged in|landed in|fixed in|taken by)\s+([0-9a-f]{9,40})\b", header)
    if m and git(d, "merge-base", "--is-ancestor", m.group(1), cand).returncode == 0:
        return m.group(1)
    return ""


def try_patch(sc: Scratch, d: Path, base: str, cand: str, name: str, text: str, files: list[str]) -> dict:
    """{"name","verdict","files":[{path,verdict,detail}],"notes":[...]}. A patch that APPLIES is laid on the scratch index."""
    fds = split_patch(text)
    res = {"name": name, "verdict": "", "files": [], "notes": []}
    hdr = upstream_header(text)
    sup = superseded_by(d, cand, hdr)
    if sup:
        res.update(verdict="NO LONGER NEEDED", notes=[f"its header says it is superseded by {sup}, and that commit is an ancestor of the candidate: Hermes carries the change itself"])
        res["files"] = [{"path": fd["path"], "verdict": "NO LONGER NEEDED", "detail": "carried upstream"} for fd in fds]
        return res
    if not fds:
        res.update(verdict="STALE", notes=["the patch has no file diffs"])
        return res
    per = []
    for fd in fds:
        path = fd["path"]
        row = {"path": path, "verdict": "", "detail": ""}
        if fd["kind"] in ("modify", "delete", "rename") and sc.has(fd["old"]) and sc.g("cat-file", "-e", f":{fd['old']}").returncode != 0:
            row.update(verdict=NOT_ON_DISK, detail=f"the file's contents are not in this checkout (a partial clone); nothing is fetched")
        elif fd["kind"] in ("modify", "delete", "rename") and not sc.has(fd["old"]):
            row.update(verdict="TARGET MOVED", detail=f"{fd['old']} is not in the candidate: " + where_did_it_go(sc, d, base, cand, fd["old"], files))
        else:
            ok, err = sc.apply(fd["text"], check=True)
            if ok:
                row.update(verdict="APPLIES")
            else:
                rev_ok, _ = sc.apply(fd["text"], check=True, reverse=True)
                if rev_ok:
                    row.update(verdict="NO LONGER NEEDED", detail="the change is already in the file")
                else:
                    bad = []
                    for i, h in enumerate(fd["hunks"], 1):
                        ok_h, _ = sc.apply(fd["header"] + h, check=True)
                        if ok_h:
                            continue
                        in_h, _ = sc.apply(fd["header"] + h, check=True, reverse=True)
                        head = h.splitlines()[0][:48]
                        bad.append((i, head, in_h, h))
                    row["verdict"] = "STALE"
                    if bad:
                        parts = []
                        for i, head, in_h, h in bad:
                            parts.append(f"hunk {i} ({head}) " + ("is already in the file" if in_h
                                                                  else "does not fit; " + upstream_change(d, base, cand, fd["old"], h)))
                        row["detail"] = "; ".join(parts)
                    else:
                        row["detail"] = "the file diff does not apply as a whole" + (f" ({err[:120]})" if err else "")
        per.append((fd, row))
        res["files"].append(row)
    kinds = [r["verdict"] for _, r in per]
    if NOT_ON_DISK in kinds:
        res["verdict"] = NOT_ON_DISK
    elif "TARGET MOVED" in kinds:
        res["verdict"] = "TARGET MOVED"
    elif all(k == "NO LONGER NEEDED" for k in kinds):
        res["verdict"] = "NO LONGER NEEDED"
    elif all(k == "APPLIES" for k in kinds):
        res["verdict"] = "APPLIES"
        # a landing on a file the code does not use
        for fd, row in per:
            if fd["kind"] != "new":
                why = target_problem(sc, fd["old"], files)
                if why:
                    row["verdict"], row["detail"] = "TARGET MOVED", why
                    res["verdict"] = "TARGET MOVED"
        added = [ln[1:] for fd, _ in per if fd["path"].endswith(".py") for h in fd["hunks"] for ln in h.splitlines()[1:] if ln[:1] == "+"]
        for why in shim_imports(sc, added, files):
            res["notes"].append(why)
            res["verdict"] = "TARGET MOVED"
    else:
        res["verdict"] = "STALE"
        if "NO LONGER NEEDED" in kinds:
            res["notes"].append("part of the patch is already in the tree (" + ", ".join(r["path"] for _, r in per if r["verdict"] == "NO LONGER NEEDED") + ")")
    if res["verdict"] != "APPLIES" and hdr and re.search(r"drop when", hdr):
        res["notes"].append(f"its header says: \"{hdr[:100]}\": read the candidate for the change before re-cutting")
    if res["verdict"] == "APPLIES":
        sc.apply(text)      # lay it on the scratch index so the next patch sees it
    return res


# ------------------------------------------------------------------------------------------------ the rest of the checks

def new_hosts(d: Path, base: str, cand: str) -> dict:
    """Hosts the candidate's Python code names (http/https URLs, not in tests or docs) that the recorded version did not."""
    if git(d, "cat-file", "-e", f"{base}^{{commit}}").returncode != 0:
        return {"ok": False, "why": f"base commit {base[:12]} {NOT_ON_DISK}", "new": []}

    def hosts(rev: str) -> set[str]:
        r = git(d, "grep", "-I", "-h", "-o", "-E", r"https?://[A-Za-z0-9._-]+", rev, "--", "*.py", ":(exclude)tests", ":(exclude)*/tests/*",
                timeout=300)
        if r.returncode not in (0, 1):
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[:120])
        out = set()
        for ln in _out(r).splitlines():
            h = ln.split("//", 1)[-1].lower()
            if h and not h.startswith(LOOPBACK) and "." in h and not h.endswith(LOOPBACK):
                out.add(h)
        return out

    try:
        b, c = hosts(base), hosts(cand)
    except RuntimeError as e:
        return {"ok": False, "why": f"{NOT_ON_DISK} or unreadable: {e}", "new": []}
    return {"ok": True, "new": sorted(c - b), "gone": len(b - c), "now": len(c)}


def switch_readback(sc: Scratch, series_text: str = "") -> list[dict]:
    """Does the candidate's code still read each outcall switch (the master key from patches 240 / 250, four settings, two launch variables) (the key's name appears in non-test code)?"""
    out = []
    for key, rx in SWITCH_KEYS:
        r = sc.g("grep", "--cached", "-l", "-E", rx, "--", "*.py", ":(exclude)tests", ":(exclude)*/tests/*")
        ok = bool(_out(r).strip())
        own = bool(re.search(r"(?m)^\+.*\b" + key.split(".")[-1] + r"\b", series_text)) and key == "network.outcalls"
        out.append({"key": key, "files": len(_out(r).split()), "ok": ok or own, "by_patch": own})
    return out


def run_outcall_tests(python: str = sys.executable, timeout: int = 600) -> dict:
    res = {}
    for f in ("tests/test_hermes_outcalls_off.py", "tests/test_hermes_outcalls_inherit.py"):
        if not (KREW / f).is_file():
            res[f] = "NOT RUN (file missing)"
            continue
        r = subprocess.run([python, "-m", "pytest", "-q", "-p", "no:cacheprovider", f], cwd=str(KREW), capture_output=True, text=True,
                           timeout=timeout)
        tail = (r.stdout.strip().splitlines() or ["(no output)"])[-1]
        res[f] = ("pass: " if r.returncode == 0 else "FAIL: ") + tail
    return res


def run_patch_tests(d: Path, cand: str, applied: list[dict], python: str | None) -> str:
    """Each applied patch's own tests, in a scratch worktree of the candidate with the applying patches laid on."""
    tests = []
    for e in applied:
        for t in e.get("tests") or []:
            if t not in tests:
                tests.append(t)
    if not tests:
        return "skipped: no applying patch declares a test"
    if not python:
        try:
            sys.path.insert(0, str(KREW / "scripts"))
            import krew_hermes as KH  # noqa: PLC0415
            python = KH.runtime_python()
        except Exception as e:  # noqa: BLE001
            return f"skipped: Hermes's python was not found ({str(e)[:100]}); name one with --python"
    if subprocess.run([python, "-c", "import pytest"], capture_output=True).returncode != 0:
        return "skipped: that python has no pytest"
    with tempfile.TemporaryDirectory(prefix="krew-candidate-wt-") as td:
        wt = Path(td) / "tree"
        if git(d, "worktree", "add", "--detach", str(wt), cand).returncode != 0:
            return "skipped: could not make a scratch worktree (the candidate's files are not all on disk?)"
        try:
            for e in applied:
                r = git(wt, "apply", "--whitespace=nowarn", str(PATCHES / e["file"]))
                if r.returncode != 0:
                    return f"FAIL: {e['file']} did not apply in the scratch worktree"
            home = Path(td) / "home"
            home.mkdir()
            env = {**os.environ, "HOME": str(home), "HERMES_HOME": str(home / ".hermes"), "PYTHONDONTWRITEBYTECODE": "1"}
            r = subprocess.run([python, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests], cwd=str(wt), env=env,
                               capture_output=True, text=True, timeout=1800)
            return ("pass: " if r.returncode == 0 else "FAIL: ") + (r.stdout.strip().splitlines() or ["(no output)"])[-1]
        finally:
            git(d, "worktree", "remove", "--force", str(wt))


# ------------------------------------------------------------------------------------------------ the whole run

def candidate(d: Path, *, lst: dict, entry: dict, pin: dict, commit: str = "HEAD", patches_dir: Path = PATCHES,
              out_dir: Path | None = None, out_base: Path | None = None, do_tests: bool = True, python: str | None = None, run_outcalls: bool = True) -> dict:
    """Try `pin`'s series on `commit` of checkout `d`. Returns the report dict (and writes the draft when out_dir is given)."""
    r = git(d, "rev-parse", "--verify", "-q", f"{commit}^{{commit}}")
    if r.returncode != 0:
        return {"ok": False, "error": f"{commit} is not a commit in {d} ({NOT_ON_DISK}; nothing is fetched)"}
    cand = _out(r).strip()
    base = pin["commit"]
    sc = Scratch(d, cand)
    try:
        err = sc.read_tree()
        if err:
            return {"ok": False, "error": f"the candidate's files are {NOT_ON_DISK} here ({err}); nothing is fetched"}
        files = sc.files()
        rows = []
        for e in pin["patches"]:
            pf = patches_dir / e["file"]
            row = try_patch(sc, d, base, cand, e["file"], pf.read_text(encoding="utf-8", errors="replace"), files)
            # a later patch that fails on a file an earlier skipped patch also touches may only depend on it
            if row["verdict"] in ("STALE", "TARGET MOVED", "APPLIES"):
                mine = {f["path"] for f in row["files"]}
                dep = [p["name"] for p in rows if p["verdict"] in ("STALE", "TARGET MOVED", "NO LONGER NEEDED")
                       and mine & {f["path"] for f in p["files"]}]
                if dep:
                    row["notes"].append("it touches a file that " + ", ".join(dep) + " also touches and was not laid on; "
                                        + ("it applies without it, but check it again after that one is re-cut" if row["verdict"] == "APPLIES"
                                           else "it may only depend on that"))
            row["tests"] = e.get("tests") or []
            row["file"] = e["file"]
            row["sha256"] = e.get("sha256", "")
            rows.append(row)
        version = ""
        m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', _out(git(d, "show", f"{cand}:pyproject.toml")))
        if m:
            version = m.group(1)
        describe = _out(git(d, "describe", "--tags", "--always", cand)).strip() or cand[:12]
        if version in ("", "0.0.0"):
            version = describe
        rep = {"ok": True, "checkout": str(d), "commit": cand, "describe": describe, "version": version, "from": entry["id"],
               "base": base, "base_on_disk": git(d, "cat-file", "-e", f"{base}^{{commit}}").returncode == 0, "patches": rows,
               "counts": {v: sum(1 for x in rows if x["verdict"] == v) for v in VERDICTS}}
        rep["switches"] = switch_readback(sc, "\n".join((patches_dir / e["file"]).read_text(encoding="utf-8", errors="replace") for e in pin["patches"]))
        rep["hosts"] = new_hosts(d, base, cand)
    finally:
        sc.close()
    rep["outcall_tests"] = run_outcall_tests() if run_outcalls else {"-": "not run (--no-outcall-tests)"}
    applying = [{"file": x["file"], "tests": x["tests"]} for x in rows if x["verdict"] == "APPLIES"]
    rep["patch_tests"] = run_patch_tests(d, cand, applying, python) if do_tests else "not run (--no-tests)"
    rep["todo"] = todo_line(rep)
    if out_dir is not None or out_base is not None:
        rep["draft"] = write_draft(rep, lst, entry, pin, Path(out_dir) if out_dir is not None else Path(out_base) / rep["commit"][:7])
    return rep


def todo_line(rep: dict) -> str:
    c = rep["counts"]
    steps = []
    if c[NOT_ON_DISK]:
        steps.append(f"{c[NOT_ON_DISK]} patch(es) could not be read (NOT ON DISK: a partial clone): use a full checkout, nothing is fetched for you")
    n = c["STALE"] + c["TARGET MOVED"]
    if n:
        steps.append(f"re-cut the {n} patch(es) marked STALE / TARGET MOVED into patches/hermes-{rep['commit'][:7]}/")
    if c["NO LONGER NEEDED"]:
        steps.append(f"list the {c['NO LONGER NEEDED']} NO LONGER NEEDED patch(es) under `retired` with the reason")
    if rep["hosts"].get("new"):
        steps.append(f"read the {len(rep['hosts']['new'])} new host(s) against the outcall audit rows and patch or switch each")
    if any(not s["ok"] for s in rep["switches"]):
        steps.append("find where the moved outcall switch(es) went (a key the code no longer reads is a switch that does nothing)")
    steps.append("run the fenced team run under the network guard (a fresh install from the tree, one real job, zero guard entries: "
                 "the part L4 / L5 run)")
    return ("BEFORE THIS ENTRY MAY BE LISTED: " + "; then ".join(steps)
            + ". Until then it stays a draft: `recommended` and config/hermes-tested.json are untouched.")


def write_draft(rep: dict, lst: dict, entry: dict, pin: dict, out: Path) -> dict:
    short = rep["commit"][:7]
    out.mkdir(parents=True, exist_ok=True)
    keep = [{"file": x["file"], "sha256": x["sha256"], "tests": x["tests"]} for x in rep["patches"] if x["verdict"] == "APPLIES"]
    todo = [{"file": x["file"], "verdict": x["verdict"],
             "why": "; ".join([f"{f['path']}: {f['detail']}" for f in x["files"] if f["verdict"] != "APPLIES" and f["detail"]] + x["notes"])}
            for x in rep["patches"] if x["verdict"] in ("STALE", "TARGET MOVED")]
    retired = [{"file": x["file"], "why": "the candidate already carries this change (it reverse-applies): " +
                ", ".join(f["path"] for f in x["files"])} for x in rep["patches"] if x["verdict"] == "NO LONGER NEEDED"]
    pin_d = {"draft": True, "about": f"DRAFT written by `krew-hermes-update.py candidate` from the {entry['id']} series. `patches` holds only the "
             "patches that applied unchanged (their files are those of the old series); `todo` must be re-cut before this pin may be used.",
             "repo": pin.get("repo", ""), "commit": rep["commit"], "describe": rep["describe"], "version": rep["version"] or pin.get("version", ""),
             "python": pin.get("python", ""), "patches": keep, "todo": todo, "retired": retired,
             "candidate_report": {"counts": rep["counts"], "new_hosts": rep["hosts"].get("new", []),
                                  "switches": {s["key"]: s["ok"] for s in rep["switches"]}}}
    entry_d = {"id": f"draft-{short}", "version": rep["version"] or "?", "describe": rep["describe"], "commit": rep["commit"],
               "repo": entry.get("repo", ""), "pin_file": str(out / "pin.json") if out.is_absolute() and KREW not in out.parents else f"config/drafts/{short}/pin.json", "tested": None,
               "note": "DRAFT: not tested, not listed. " + rep["todo"]}
    (out / "pin.json").write_text(json.dumps(pin_d, indent=2) + "\n", encoding="utf-8")
    (out / "entry.json").write_text(json.dumps(entry_d, indent=2) + "\n", encoding="utf-8")
    (out / "report.txt").write_text(format_report(rep) + "\n", encoding="utf-8")
    return {"dir": str(out), "files": ["entry.json", "pin.json", "report.txt"]}


def format_report(rep: dict) -> str:
    if not rep.get("ok"):
        return "candidate: " + rep.get("error", "failed")
    L = [f"CANDIDATE {rep['describe']} ({rep['commit'][:12]}, version {rep['version'] or '?'}) in {rep['checkout']}",
         f"series tried: {rep['from']} ({len(rep['patches'])} patches, recorded at {rep['base'][:12]}"
         + ("" if rep["base_on_disk"] else f"; that commit is {NOT_ON_DISK}: no upstream change can be named") + ")", ""]
    for x in rep["patches"]:
        L.append(f"{x['verdict']:17} {x['name']}")
        for f in x["files"]:
            if f["verdict"] != "APPLIES" or x["verdict"] != "APPLIES":
                if f["detail"] or f["verdict"] != x["verdict"]:
                    L.append(f"{'':19}- {f['path']}: {f['verdict']}" + (f": {f['detail']}" if f["detail"] else ""))
        for n in x["notes"]:
            L.append(f"{'':19}- {n}")
    c = rep["counts"]
    L += ["", "TOTAL: " + ", ".join(f"{c[v]} {v}" for v in VERDICTS), ""]
    L.append("outcall switches read by the candidate: " + ", ".join(f"{s['key']} {'by Krew patch' if s.get('by_patch') else 'yes' if s['ok'] else 'NO'}" for s in rep["switches"]))
    h = rep["hosts"]
    L.append("new hosts in the candidate's code: " + (h["why"] if not h["ok"] else
                                                      (f"{len(h['new'])}: " + ", ".join(h["new"][:25]) + (" ..." if len(h["new"]) > 25 else "")
                                                       if h["new"] else "none")))
    for k, v in rep["outcall_tests"].items():
        L.append(f"outcall test {k}: {v}")
    L.append(f"patch tests: {rep['patch_tests']}")
    if rep.get("draft"):
        L.append(f"draft entry + pin written to {rep['draft']['dir']}")
    L += ["", rep["todo"]]
    return "\n".join(L)


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()
