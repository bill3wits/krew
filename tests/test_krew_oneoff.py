"""krew-oneoff (part U): a one-off team from one file, against a FAKE kanban command and a FAKE heat reader.
Nothing here touches a real board, ~/.krew, ~/.hermes* or the network."""
from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "crew" / "lib"))
import krew_oneoff as K  # noqa: E402

FAKE = ROOT / "tests" / "fake_kanban.py"
CLI = ROOT / "crew" / "scripts" / "krew-oneoff.py"

JOB = """
title: Check the notes
workers: 1
minutes_per_part: 10
parts:
  - id: a
    role: bash
    task: Read the notes.
    done_when: REPORT.md lists the asks.
    folder: {w}/a
  - id: b
    route: ada
    task: Check the list.
    done_when: REPORT.md says what is missing.
    folder: {w}/b
  - id: c
    role: vera
    task: Review.
    done_when: REPORT.md has a verdict.
    folder: {w}/c
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    wrap = tmp_path / "bin" / "hermes"
    wrap.parent.mkdir()
    wrap.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE} \"$@\"\n")
    wrap.chmod(0o755)
    state = tmp_path / "state.json"
    heat = tmp_path / "heat.txt"
    heat.write_text("60")
    sens = tmp_path / "bin" / "sensors"
    sens.write_text(f"#!/bin/sh\nT=$(cat {heat})\necho \"Tctl:         +$T.0°C\"\necho \"Tccd1:        +$T.0°C\"\necho \"Tccd2:        +50.0°C\"\n")
    sens.chmod(0o755)
    smi = tmp_path / "bin" / "nvidia-smi"
    smi.write_text("#!/bin/sh\necho 55\n")
    smi.chmod(0o755)
    monkeypatch.setenv("HERMES_BIN", str(wrap))
    monkeypatch.setenv("FAKE_KANBAN_STATE", str(state))
    monkeypatch.setenv("KREW_ONEOFF_SENSORS", str(sens))
    monkeypatch.setenv("KREW_ONEOFF_NVIDIA_SMI", str(smi))
    monkeypatch.setenv("KREW_HOME", str(tmp_path / "krewhome"))
    monkeypatch.setenv("KREW_ONEOFF_HOME", str(tmp_path / "oneoff"))
    monkeypatch.setenv("KREW_ONEOFF_REPORTS", str(tmp_path / "reports"))
    monkeypatch.setenv("KREW_QUIET_BOARDS_DIR", str(tmp_path / "quiet"))
    monkeypatch.setenv("KREW_T0_LOG", str(tmp_path / "t0.jsonl"))
    monkeypatch.setenv("KREW_REAL_HOME", str(tmp_path / "realhome"))
    job = tmp_path / "job.yaml"
    job.write_text(JOB.format(w=tmp_path / "work"))

    class E:
        pass
    e = E()
    e.tmp, e.job, e.heat, e.state = tmp_path, job, heat, state
    e.st = lambda: json.loads(state.read_text())
    return e


def calls(e, *words):
    return [c for c in e.st()["calls"] if all(w in c for w in words)]


def finish(e, slug, tid):
    s = e.st()
    s["boards"][slug]["tasks"][tid]["status"] = "done"
    s["boards"][slug]["tasks"][tid]["result"] = "all good"
    e.state.write_text(json.dumps(s))


def slug_of(e):
    return next(iter(e.st()["boards"]))


# ------------------------------------------------------------- the file checker

def check_text(text, tmp_path):
    p = tmp_path / "j.yaml"
    p.write_text(text)
    return K.check(K.load_file(p))


def test_a_good_file_passes_with_defaults(env):
    job, faults, _n = K.check(K.load_file(env.job))
    assert faults == [] and job["workers"] == 1 and job["announce"] is False
    assert job["heat"] == {"cpu": 85.0, "half": 90.0, "card": 90.0}


@pytest.mark.parametrize("edit,word", [
    ("title: Check the notes", "title: ''", ),
])
def test_missing_title_is_refused(env, edit, word):
    _j, faults, _n = check_text(JOB.format(w="/tmp/x/y").replace(edit, word), env.tmp)
    assert any("title" in f for f in faults)


def test_every_fault_is_found_in_plain_words(env):
    text = """
title: T
workers: 9
colour: red
heat: {cpu: 200, wat: 1}
announce: maybe
parts:
  - role: crissa
    task: x
    done_when: y
    folder: /tmp/a/b
  - role: bash
    route: ada
    task: ''
    done_when: y
    folder: relative/dir
  - role: wizard
    task: x
    done_when: y
    folder: %s/.krew/stuff
  - task: x
    done_when: y
    folder: /tmp/a/c
""" % (env.tmp / "realhome")
    _j, faults, _n = check_text(text, env.tmp)
    blob = "\n".join(faults)
    for need in ("workers must be", "Unknown line 'colour'", "heat cpu", "Unknown heat line", "announce must be",
                 "front door", "not both", "needs the task", "must be a full path", "not one of", "running install",
                 "give a role"):
        assert need in blob, (need, blob)


def test_empty_and_wrong_shapes(env):
    assert K.check({"title": "T"})[1]
    assert any("at least one" in f for f in K.check({"title": "T", "parts": []})[1])
    with pytest.raises(K.OneoffError):
        K.load_file(env.tmp / "missing.yaml")
    (env.tmp / "list.yaml").write_text("- 1\n- 2\n")
    with pytest.raises(K.OneoffError):
        K.load_file(env.tmp / "list.yaml")


def test_a_json_file_is_read_too(env):
    p = env.tmp / "j.json"
    p.write_text(json.dumps({"title": "T", "parts": [{"role": "bash", "task": "t", "done_when": "d",
                                                      "folder": str(env.tmp / "w")}]}))
    assert K.check(K.load_file(p))[1] == []


def test_up_refuses_a_bad_file_and_makes_nothing(env):
    env.job.write_text("title: ''\nparts: []\n")
    with pytest.raises(K.OneoffError) as e:
        K.up(env.job, K.Board())
    assert "fault" in str(e.value) and not env.state.exists()


# ------------------------------------------------------------- up

def test_up_makes_board_cards_quiet_file_and_record(env):
    out = io.StringIO()
    slug = K.up(env.job, K.Board(), out)
    assert slug.startswith("oneoff-") and "check-the-notes" in slug
    s = env.st()
    assert list(s["boards"]) == [slug]
    tasks = list(s["boards"][slug]["tasks"].values())
    assert len(tasks) == 3
    first = tasks[0]["args"]
    assert "--workspace" in first and first[first.index("--workspace") + 1] == f"dir:{env.tmp / 'work' / 'a'}"
    assert "Write only inside" in first[first.index("--body") + 1]
    assert first[first.index("--assignee") + 1] == "bash" and tasks[1]["assignee"] == "ada"
    assert first[first.index("--max-runtime") + 1] == "10m"
    assert (env.tmp / "quiet" / slug).is_file()
    rec = K.read_record(slug)
    assert rec["made_by_oneoff"] and len(rec["tasks"]) == 3
    assert (env.tmp / "work" / "a").is_dir()
    assert "quiet (nothing spoken)" in out.getvalue()


def test_up_with_announce_true_makes_no_quiet_file(env):
    env.job.write_text(env.job.read_text().replace("workers: 1", "workers: 1\nannounce: true"))
    out = io.StringIO()
    slug = K.up(env.job, K.Board(), out)
    assert not (env.tmp / "quiet" / slug).exists() and "read aloud" in out.getvalue()


def test_the_worker_limit_is_a_parent_chain(env):
    K.up(env.job, K.Board(), io.StringIO())
    ts = list(env.st()["boards"][slug_of(env)]["tasks"].values())
    assert ts[0]["parents"] == [] and ts[1]["parents"] == [ts[0]["id"]] and ts[2]["parents"] == [ts[1]["id"]]
    assert [t["status"] for t in ts] == ["ready", "todo", "todo"]


def test_two_workers_chain_by_two(env):
    env.job.write_text(env.job.read_text().replace("workers: 1", "workers: 2"))
    K.up(env.job, K.Board(), io.StringIO())
    ts = list(env.st()["boards"][slug_of(env)]["tasks"].values())
    assert ts[0]["parents"] == [] and ts[1]["parents"] == [] and ts[2]["parents"] == [ts[0]["id"]]


def test_a_failed_card_stops_up_and_names_down(env, monkeypatch):
    class Bad(K.Board):
        def on(self, slug, *a, **k):
            return 1, "refused"
    with pytest.raises(K.OneoffError) as e:
        K.up(env.job, Bad(), io.StringIO())
    assert "down" in str(e.value)
    assert K.read_record(K.all_records()[0]["slug"])           # the half-made team can still be taken down


# ------------------------------------------------------------- run: workers, heat, time

def run_pass(e, slug, dispatch=True, now=1000.0, heat=None):
    rec = K.need_record(slug)
    out = io.StringIO()
    r = K._pass(slug, rec, K.Board(), dispatch=dispatch, out=out, now=now, reader=heat or K.read_heat)
    K.write_record(rec)
    return r, out.getvalue()


def statuses(e, slug):
    return [t["status"] for t in e.st()["boards"][slug]["tasks"].values()]


def test_run_never_has_more_than_one_worker_at_once(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    run_pass(env, slug)
    assert statuses(env, slug).count("running") == 1
    run_pass(env, slug, now=1010)
    assert statuses(env, slug).count("running") == 1
    tids = list(K.read_record(slug)["tasks"].values())
    finish(env, slug, tids[0])
    run_pass(env, slug, now=1020)
    assert statuses(env, slug) == ["done", "running", "todo"]
    dispatches = calls(env, "dispatch")
    assert dispatches and all(c[c.index("--max") + 1] == "1" for c in dispatches)


def test_two_workers_run_two(env):
    env.job.write_text(env.job.read_text().replace("workers: 1", "workers: 2"))
    slug = K.up(env.job, K.Board(), io.StringIO())
    run_pass(env, slug)
    assert statuses(env, slug).count("running") == 2


def test_status_line_per_part(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    _r, text = run_pass(env, slug)
    assert "part a (bash): running" in text and "part b (ada routes): todo" in text and "0 of 3" in text


def test_heat_blocks_the_running_card_and_resumes_under_the_line(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    run_pass(env, slug)
    tid = K.read_record(slug)["tasks"]["a"]
    env.heat.write_text("88")
    _r, text = run_pass(env, slug, now=1100)
    assert statuses(env, slug)[0] == "blocked" and "held for heat" in text and "processor 88 C" in text
    assert calls(env, "reclaim", tid) and calls(env, "block", tid)
    assert "Heat stop" in env.st()["boards"][slug]["tasks"][tid]["block_reason"]
    n = len(calls(env, "dispatch"))
    run_pass(env, slug, now=1200)                                 # still hot: nothing starts
    assert len(calls(env, "dispatch")) == n and statuses(env, slug)[0] == "blocked"
    env.heat.write_text("84")                                     # under 85 but not under 85 minus the margin
    run_pass(env, slug, now=1300)
    assert statuses(env, slug)[0] == "blocked"
    env.heat.write_text("70")
    run_pass(env, slug, now=1400)
    assert calls(env, "unblock", tid)
    assert statuses(env, slug)[0] in ("ready", "running")


def test_either_half_or_the_card_also_stops_it(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    run_pass(env, slug)
    h, _n = {"cpu": 70.0, "half": 91.0}, []
    run_pass(env, slug, now=1100, heat=lambda: (h, []))
    assert statuses(env, slug)[0] == "blocked"
    rec = K.read_record(slug)
    assert "processor half" in rec["held"][rec["tasks"]["a"]]["why"]


def test_heat_is_skipped_with_a_plain_note_when_not_readable(env, monkeypatch):
    monkeypatch.setenv("KREW_ONEOFF_SENSORS", "/nonexistent/sensors")
    monkeypatch.setenv("KREW_ONEOFF_NVIDIA_SMI", "/nonexistent/smi")
    slug = K.up(env.job, K.Board(), io.StringIO())
    _r, text = run_pass(env, slug)
    assert "note: processor heat is not read" in text and "card heat is not read" in text
    assert statuses(env, slug).count("running") == 1


def test_the_time_limit_blocks_a_stuck_part(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    run_pass(env, slug, now=1000)
    tid = K.read_record(slug)["tasks"]["a"]
    run_pass(env, slug, now=1000 + 9 * 60)
    assert statuses(env, slug)[0] == "running"
    _r, text = run_pass(env, slug, now=1000 + 11 * 60)
    assert statuses(env, slug)[0] == "blocked" and "stopped: time limit" in text
    assert "Time limit" in env.st()["boards"][slug]["tasks"][tid]["block_reason"]
    run_pass(env, slug, now=1000 + 30 * 60)                        # never resumed by the heat path
    assert statuses(env, slug)[0] == "blocked"


def test_time_held_for_heat_is_not_counted(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    run_pass(env, slug, now=1000)
    env.heat.write_text("90")
    run_pass(env, slug, now=1000 + 8 * 60)                         # 8 min spent, then held
    env.heat.write_text("60")
    run_pass(env, slug, now=1000 + 60 * 60)                        # an hour later: resumed
    run_pass(env, slug, now=1000 + 60 * 60 + 60)
    s = statuses(env, slug)[0]
    assert s in ("ready", "running")


def test_run_loop_ends_when_every_part_is_done(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    tids = list(K.read_record(slug)["tasks"].values())
    state = {"n": 0}

    def sleep(_s):
        finish(env, slug, tids[state["n"]])
        state["n"] += 1
    out = io.StringIO()
    rc = K.run_loop(slug, K.Board(), out=out, sleep=sleep, interval=0, max_passes=10)
    assert rc == 0 and statuses(env, slug) == ["done"] * 3 and "3 of 3" in out.getvalue()


def test_watch_starts_nothing(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    K.run_loop(slug, K.Board(), dispatch=False, once=True, out=io.StringIO())
    assert not calls(env, "dispatch")


# ------------------------------------------------------------- gather

def test_gather_page_has_results_failures_and_gate_refusals(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    rec = K.read_record(slug)
    finish(env, slug, rec["tasks"]["a"])
    s = env.st()
    t = s["boards"][slug]["tasks"][rec["tasks"]["b"]]
    t["status"], t["block_reason"] = "blocked", "could not read the folder"
    env.state.write_text(json.dumps(s))
    (env.tmp / "work" / "a" / "REPORT.md").write_text("done")
    import datetime as dt
    now = dt.datetime.now().isoformat(timespec="seconds")
    (env.tmp / "t0.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"ts": now, "mode": "enforce", "tool": "terminal", "reason": "writes outside the fence", "profile": "bash"},
        {"ts": now, "mode": "report", "tool": "terminal", "reason": "curl a url", "profile": "bash"},
        {"ts": now, "mode": "enforce", "tool": "terminal", "reason": "someone else", "profile": "lila"},
        {"ts": now, "mode": "enforce", "tool": "x", "reason": "other card", "card": "t_zzzzzzzz", "profile": "bash"},
    ]) + "\n")
    page = K.gather(slug, K.Board(), io.StringIO())
    text = page.read_text()
    assert page.parent == env.tmp / "reports"
    assert "Part a (bash): done" in text and "all good" in text and "REPORT.md" in text
    assert "NOT FINISHED (blocked): could not read the folder" in text
    assert "writes outside the fence" in text and "Would have been refused" in text and "curl a url" in text
    assert "someone else" not in text and "other card" not in text


def test_gather_with_no_log_says_nothing_refused(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    text = K.gather(slug, K.Board(), io.StringIO()).read_text()
    assert "Nothing was refused" in text


# ------------------------------------------------------------- down

def test_down_archives_removes_what_up_made_and_keeps_reports(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    page = K.gather(slug, K.Board(), io.StringIO())
    assert K.down(slug, K.Board(), io.StringIO()) == 0
    assert env.st()["boards"][slug]["archived"] is True
    assert not (env.tmp / "quiet" / slug).exists() and not K.scratch_dir(slug).exists()
    assert page.is_file() and (env.tmp / "work" / "a").is_dir()
    assert not calls(env, "--delete")


def test_down_twice_is_safe(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    K.down(slug, K.Board(), io.StringIO())
    n = len(env.st()["calls"])
    out = io.StringIO()
    assert K.down(slug, K.Board(), out) == 0 and "already down" in out.getvalue()
    assert len(env.st()["calls"]) == n


def test_down_leaves_a_quiet_file_it_did_not_make(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    rec = K.read_record(slug)
    rec["quiet_made"] = False
    K.write_record(rec)
    K.down(slug, K.Board(), io.StringIO())
    assert (env.tmp / "quiet" / slug).exists()


def test_down_refuses_a_board_it_did_not_make(env):
    s = {"boards": {"oneoff-20260101-0000-theirs": {"tasks": {}, "archived": False},
                    "crew": {"tasks": {}, "archived": False}}, "calls": [], "n": 0}
    env.state.write_text(json.dumps(s))
    for name in ("oneoff-20260101-0000-theirs", "crew", "default"):
        with pytest.raises(K.OneoffError) as e:
            K.down(name, K.Board(), io.StringIO())
        assert "was not made by krew-oneoff" in str(e.value)
    assert not calls(env, "rm") and not s["boards"]["crew"]["archived"]


def test_down_refuses_a_forged_record_without_the_mark(env):
    slug = K.up(env.job, K.Board(), io.StringIO())
    rec = K.read_record(slug)
    rec["made_by_oneoff"] = False
    K.write_record(rec)
    with pytest.raises(K.OneoffError):
        K.down(slug, K.Board(), io.StringIO())


def test_no_board_named_and_more_than_one_up_is_a_plain_refusal(env):
    with pytest.raises(K.OneoffError) as e:
        K.pick_slug(None)
    assert "No one-off team is up" in str(e.value)
    K.up(env.job, K.Board(), io.StringIO())
    assert K.pick_slug(None).startswith("oneoff-")


# ------------------------------------------------------------- the dry run and the command line

def test_dry_run_prints_every_board_command_and_runs_none(env):
    out = io.StringIO()
    b = K.Board(dry_run=True, out=out)
    K.up(env.job, b, out)
    text = out.getvalue()
    assert text.count("would run:") == 4 and "boards create oneoff-" in text and "would make the quiet file" in text
    assert not env.state.exists() and not (env.tmp / "quiet").exists() and not (env.tmp / "oneoff").exists()
    assert not (env.tmp / "work").exists()


def test_cli_end_to_end_through_the_fake_on_a_path(env):
    def cli(*a):
        return subprocess.run([sys.executable, str(CLI), *a], capture_output=True, text=True, env=None)
    r = cli("check", str(env.job))
    assert r.returncode == 0 and "is good" in r.stdout
    r = cli("up", str(env.job))
    assert r.returncode == 0 and "is up" in r.stdout, r.stdout + r.stderr
    r = cli("run", "--once")
    assert r.returncode in (0, 1) and "part a (bash): running" in r.stdout
    r = cli("gather")
    assert r.returncode == 0 and "Report:" in r.stdout
    r = cli("down")
    assert r.returncode == 0 and "is down" in r.stdout
    r = cli("down")
    assert r.returncode == 2 and "No one-off team is up" in r.stdout
    r = cli("down", "crew")
    assert r.returncode == 2 and "not made by krew-oneoff" in r.stdout


def test_cli_dry_run_flag_either_side(env):
    for argv in (["--dry-run", "up", str(env.job)], ["up", str(env.job), "--dry-run"]):
        r = subprocess.run([sys.executable, str(CLI), *argv], capture_output=True, text=True)
        assert r.returncode == 0 and "would run:" in r.stdout
    assert not env.state.exists()


def test_cli_refusal_is_plain(env):
    env.job.write_text("title: x\n")
    r = subprocess.run([sys.executable, str(CLI), "up", str(env.job)], capture_output=True, text=True)
    assert r.returncode == 2 and "fault" in r.stdout and "Traceback" not in r.stderr
    assert " she " not in r.stdout.lower() and " her " not in r.stdout.lower()


def test_no_network_or_pull_word_in_what_it_runs(env):
    src = (ROOT / "crew" / "lib" / "krew_oneoff.py").read_text()
    for bad in ("urllib", "requests", "socket", "pkill", "docker pull", "pip install"):
        assert bad not in src
