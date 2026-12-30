"""krew's pre-push check (git passes `<local ref> <local sha> <remote ref> <remote sha>` lines on stdin).

For every pushed commit: krew's own scrub (tests/test_scrub.py's test_nothing_from_the_dev_box_ships, called directly;
pytest is not needed) runs on that commit's tree, exported to a scratch folder; each commit's names and message pass the same patterns, and its author and committer address must be a
GitHub no-reply address (or one named in this clone's own `git config --add krew.allowed-email <address>`).
Exit 1 refuses the push and says why.

ONLY WHAT THE REMOTE LACKS (k28 / E6): a new ref (a new tag, a new branch) has no remote sha, so the old range was the
whole history, which refused commits that are already public. The range is now `<local> --not --remotes=<remote name>`
(git passes the remote's name as the hook's first argument), and a push that carries nothing the remote lacks is passed
without reading anything. With no remote-tracking ref at all the range is still everything.

THE REMOTE'S OWN TIPS (k31): a clone that never fetched does not show a commit another clone already pushed. For a new
ref the hook also asks the remote it is pushing to which tips it holds (`git ls-remote`, the same remote, the same push;
5 s limit; kill KREW_PREPUSH_ASK_REMOTE=0) and treats the tips this clone has as already public. A remote that cannot
be asked changes nothing: the range stays as it was, never a pass for unread commits.
"""
from __future__ import annotations

import importlib.util
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ZERO = "0" * 40
NOREPLY = re.compile(r"^[\w.+-]+@users\.noreply\.github\.com$")


class _Inert:
    """Stands in for pytest when it is not installed: decorators hand the function back, the rest is inert."""

    def __getattr__(self, name):
        return self

    def __call__(self, *args, **kwargs):
        return args[0] if len(args) == 1 and callable(args[0]) and not kwargs else self


def load_scrub(tree: Path):
    sys.path.insert(0, str(tree / "tests"))
    try:
        import pytest  # noqa: F401
    except ImportError:
        sys.modules["pytest"] = _Inert()
    for name in ("test_krew_packages", "krew_scrub"):
        sys.modules.pop(name, None)
    try:
        spec = importlib.util.spec_from_file_location("krew_scrub", tree / "tests" / "test_scrub.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(tree / "tests"))


def remote_tips(remote_name: str) -> list[str]:
    """The shas the named remote holds as branch and tag tips and this clone also has (k31); [] when it cannot be asked."""
    if not remote_name or os.environ.get("KREW_PREPUSH_ASK_REMOTE", "1").strip() == "0":
        return []
    try:
        out = subprocess.run(["git", "ls-remote", "--heads", "--tags", remote_name], capture_output=True, text=True,
                             timeout=5, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode != 0:
        return []
    tips = []
    for ln in out.stdout.splitlines():
        sha = ln.split("\t", 1)[0].strip()
        if re.fullmatch(r"[0-9a-f]{40}", sha) and subprocess.run(["git", "cat-file", "-e", sha + "^{commit}"],
                                                                 capture_output=True).returncode == 0:
            tips.append(sha)
    return tips


def _new_ref_range(local: str, remote_name: str) -> list[str]:
    return [local, "--not", "--remotes=%s" % remote_name if remote_name else "--remotes", *remote_tips(remote_name)]


def new_commits(local: str, remote: str, remote_name: str = "") -> list[str]:
    """The commits this push adds: remote..local for an existing ref; for a new ref everything not reachable from a
    remote-tracking ref of that remote (every remote when its name is not known)."""
    if remote != ZERO:
        cmd = ["git", "rev-list", "%s..%s" % (remote, local)]
    else:
        cmd = ["git", "rev-list", *_new_ref_range(local, remote_name)]
    out = subprocess.run(cmd, capture_output=True, text=True)
    return out.stdout.split() if out.returncode == 0 else [local]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    remote_name = argv[0] if argv and not re.match(r"^[a-z]+://|^[\w.-]+@[\w.-]+:", argv[0]) else ""
    allowed = set(subprocess.run(["git", "config", "--get-all", "krew.allowed-email"], capture_output=True,
                                 text=True).stdout.split())
    bad: list[str] = []
    for line in sys.stdin.read().splitlines():
        parts = line.split()
        if len(parts) != 4 or parts[1] == ZERO:
            continue
        local, remote = parts[1], parts[3]
        if not new_commits(local, remote, remote_name):
            continue                              # the remote already has everything this push names
        with tempfile.TemporaryDirectory() as d:
            raw = subprocess.run(["git", "archive", local], capture_output=True, check=True).stdout
            tarfile.open(fileobj=io.BytesIO(raw)).extractall(d, filter="data")
            mod = load_scrub(Path(d))
            try:
                mod.test_nothing_from_the_dev_box_ships()
            except AssertionError as e:
                bad.append("%s: krew's scrub refuses the pushed tree:\n%s" % (local[:8], e))
        if remote != ZERO:
            rng = ["%s..%s" % (remote, local)]
        else:
            rng = _new_ref_range(local, remote_name)
        log = subprocess.run(["git", "log", "--format=%H%x01%an%x01%ae%x01%cn%x01%ce%x01%B%x00", *rng],
                             capture_output=True, text=True, check=True).stdout
        for rec in log.split("\x00"):
            if not rec.strip():
                continue
            sha, an, ae, cn, ce, msg = rec.strip("\n").split("\x01", 5)
            for who, mail in (("author", ae), ("committer", ce)):
                if mail not in allowed and not NOREPLY.match(mail):
                    bad.append("commit %s: the %s address is not one this repository publishes" % (sha[:8], who))
            text = "%s\n%s\n%s" % (an, cn, msg)
            for label, rx in mod.SCRUB:
                if rx.search(text):
                    bad.append("commit %s (message or names): %s" % (sha[:8], label))
            for hit in mod.name_offences("commit %s" % sha[:8], text):
                bad.append(hit)
    for b in bad:
        print(b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
