"""k28 / E6: the pre-push hook reads only the commits the remote lacks, so a new tag on public history is not refused for
a commit that is already public. Real git, in a scratch folder (HOME fenced)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / ".githooks" / "pre_push.py"
SCRUB = ('import re\nSCRUB = (("private", re.compile("PRIVATEWORD")),)\n'
         'def name_offences(rel, text, hash_sets=None):\n    return []\n'
         'def test_nothing_from_the_dev_box_ships():\n    pass\n')


def _git(cwd, *a, env=None, check=True):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=check, env=env)


def _env(tmp_path, who):
    e = dict(os.environ, HOME=str(tmp_path / "home"), GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"),
             GIT_CONFIG_SYSTEM="/dev/null", GIT_TERMINAL_PROMPT="0")
    at = "@"                                   # (written apart: the repository's scrub reads addresses in test text)
    mail = "1+x" + at + "users.noreply.github.com" if who == "ok" else "someone" + at + "example.org"
    e.update(GIT_AUTHOR_NAME="n", GIT_AUTHOR_EMAIL=mail, GIT_COMMITTER_NAME="n", GIT_COMMITTER_EMAIL=mail)
    return e


def _commit(repo, tmp_path, name, who="ok", msg="m"):
    (repo / name).write_text(name, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", msg, env=_env(tmp_path, who))
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _hook(repo, tmp_path, lines, name="origin"):
    return subprocess.run(["python3", str(HOOK), name, "url"], cwd=repo, input=lines, capture_output=True, text=True,
                          env=_env(tmp_path, "ok"))


def _setup(tmp_path):
    (tmp_path / "home").mkdir()
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(remote))
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main", env=_env(tmp_path, "ok"))
    (repo / "tests").mkdir()
    (repo / "tests" / "test_scrub.py").write_text(SCRUB, encoding="utf-8")
    _git(repo, "add", "tests")
    _git(repo, "commit", "-q", "-m", "scrub", env=_env(tmp_path, "ok"))
    _git(repo, "remote", "add", "origin", str(remote))
    return repo


def test_a_new_tag_on_public_history_passes_though_an_old_commit_was_not_clean(tmp_path):
    repo = _setup(tmp_path)
    _commit(repo, tmp_path, "old", who="bad", msg="PRIVATEWORD is in this old commit")     # public already
    old = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "push", "-q", "origin", "main", env=_env(tmp_path, "ok"))                    # (the remote now has it)
    new = _commit(repo, tmp_path, "new")
    # a new tag on the clean new commit: the remote lacks `new` only
    r = _hook(repo, tmp_path, "refs/tags/v1 %s refs/tags/v1 %s\n" % (new, "0" * 40))
    assert r.returncode == 0, r.stderr
    # the same tag line for a commit the remote already has: nothing to read, passes
    r = _hook(repo, tmp_path, "refs/tags/v0 %s refs/tags/v0 %s\n" % (old, "0" * 40))
    assert r.returncode == 0, r.stderr


def test_a_new_commit_with_a_private_word_is_still_refused(tmp_path):
    repo = _setup(tmp_path)
    _git(repo, "push", "-q", "origin", "main", env=_env(tmp_path, "ok"))
    bad = _commit(repo, tmp_path, "b", msg="PRIVATEWORD")
    r = _hook(repo, tmp_path, "refs/heads/main %s refs/heads/main %s\n" % (bad, _git(repo, "rev-parse", "origin/main").stdout.strip()))
    assert r.returncode == 1 and "private" in r.stderr
    wrong = _commit(repo, tmp_path, "c", who="bad")
    r = _hook(repo, tmp_path, "refs/tags/v2 %s refs/tags/v2 %s\n" % (wrong, "0" * 40))
    assert r.returncode == 1 and "address" in r.stderr


def test_a_new_tag_passes_when_the_remote_got_the_old_commit_from_another_clone(tmp_path):
    """k31: the clone never fetched, so its remote-tracking refs do not show the old commit that is already public;
    the hook asks the remote it is pushing to which tips it has, and reads only what is really new."""
    repo = _setup(tmp_path)
    _commit(repo, tmp_path, "old", who="bad", msg="PRIVATEWORD is in this old commit")
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(repo), str(other))
    _git(other, "push", "-q", str(tmp_path / "remote.git"), "HEAD:refs/heads/main", env=_env(tmp_path, "ok"))   # public, by another clone
    # `repo` has no remote-tracking ref for it: a plain range would be the whole history
    assert _git(repo, "branch", "-r").stdout.strip() == ""
    new = _commit(repo, tmp_path, "new")
    r = _hook(repo, tmp_path, "refs/tags/v3 %s refs/tags/v3 %s\n" % (new, "0" * 40))
    assert r.returncode == 0, r.stderr


def test_the_remote_question_has_a_kill_switch_and_a_dead_remote_is_not_a_pass(tmp_path):
    repo = _setup(tmp_path)
    _commit(repo, tmp_path, "old", who="bad", msg="PRIVATEWORD is in this old commit")
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(repo), str(other))
    _git(other, "push", "-q", str(tmp_path / "remote.git"), "HEAD:refs/heads/main", env=_env(tmp_path, "ok"))
    new = _commit(repo, tmp_path, "new")
    line = "refs/tags/v4 %s refs/tags/v4 %s\n" % (new, "0" * 40)
    env = dict(_env(tmp_path, "ok"), KREW_PREPUSH_ASK_REMOTE="0")
    r = subprocess.run(["python3", str(HOOK), "origin", "url"], cwd=repo, input=line, capture_output=True, text=True, env=env)
    assert r.returncode == 1                                      # switch off = the old behaviour: the whole history is read
    _git(repo, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    r = _hook(repo, tmp_path, line)
    assert r.returncode == 1                                      # the remote cannot be asked: read everything, never pass unread
