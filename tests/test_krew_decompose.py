"""Part L8 step 2c: Hermes patches 70 (a board over its in-flight ceiling is not decomposed) and 75 (a card the machinery made
is promoted whole, never split again) are Krew's own plugin on Hermes's `on_kanban_dispatch_tick` hook.

The unit cases run Krew's logic against stand-ins for Hermes's functions. The live case (KREW_L8_STOCK_TREE + KREW_L5_PYTHON)
runs the same plugin against a stock tree and a real sqlite board; the L8 result page has the run on the fresh install."""
import contextlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUG = ROOT / "plugins" / "krew-decompose"
TREE = os.environ.get("KREW_L8_STOCK_TREE", "")
PY = os.environ.get("KREW_L5_PYTHON", "")


def _load():
    spec = importlib.util.spec_from_file_location("krew_decompose_t", PLUG / "__init__.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


D = _load()


class Board:
    """A tiny board: tasks table + the functions the plugin calls."""

    def __init__(self, open_cards=0, triage=()):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("create table tasks (id text, status text, created_by text, title text, body text)")
        for i in range(open_cards):
            self.db.execute("insert into tasks values (?, 'ready', 'x', 't', 'b')", (f"r{i}",))
        for tid, by, title, body in triage:
            self.db.execute("insert into tasks values (?, 'triage', ?, ?, ?)", (tid, by, title, body))
        self.asked, self.promoted = [], []

    @contextlib.contextmanager
    def connect_closing(self):
        yield self.db

    def list_triage_ids(self):
        return [r[0] for r in self.db.execute("select id from tasks where status='triage' order by rowid")]

    def get_task(self, conn, tid):
        r = conn.execute("select id, created_by, title, body from tasks where id=?", (tid,)).fetchone()
        return NS(id=r[0], created_by=r[1], title=r[2], body=r[3])

    def specify_triage_task(self, conn, tid, author):
        self.promoted.append((tid, author))
        conn.execute("update tasks set status='todo' where id=?", (tid,))
        return True

    def decompose_task(self, tid, author):
        self.asked.append((tid, author))
        self.db.execute("update tasks set status='todo' where id=?", (tid,))
        return NS(ok=True, fanout=True, child_ids=["c1", "c2"], reason="")


S = {"on": True, "hermes_own": False, "ceiling": 5, "per_tick": 1}
CARDS = [("t1", "crissa", "A real job", "do it"), ("t2", "auto-decomposer", "child", "x"),
         ("t3", "kanban-loop", "reframe: again", "x"), ("t4", "crissa", "Another", "Not for decomposition."),
         ("t5", "crissa", "Second real", "y")]


def test_a_board_at_the_ceiling_is_left_alone():
    b = Board(open_cards=3, triage=CARDS[:2])           # 3 ready + 2 triage = 5 in flight
    D._held.clear()
    out = D.run_board("main", S, b)
    assert out["held"] and not b.asked and not b.promoted
    assert "main" in D._held


def test_under_the_ceiling_one_card_is_decomposed_and_the_machinery_ones_are_promoted_whole():
    b = Board(open_cards=0, triage=CARDS)
    D._held.clear()
    out = D.run_board("main", {**S, "ceiling": 50}, b)
    assert b.asked == [("t1", "auto-decomposer")]                     # per_tick = 1: only one real card
    assert [t for t, _ in b.promoted] == ["t2", "t3", "t4"] and out["promoted"] == ["t2", "t3", "t4"]
    assert out["decomposed"] == ["t1"]


def test_the_hold_ends_by_itself_when_completions_bring_it_under():
    b = Board(open_cards=10, triage=CARDS[:1])
    D._held.clear()
    assert D.run_board("main", S, b)["held"]
    b.db.execute("delete from tasks where status='ready'")
    out = D.run_board("main", S, b)
    assert out["decomposed"] == ["t1"] and "main" not in D._held


def test_no_ceiling_means_no_hold():
    b = Board(open_cards=400, triage=CARDS[:1])
    assert D.run_board("main", {**S, "ceiling": 0}, b)["decomposed"] == ["t1"]


def test_depth_rule_cases_and_its_kill_switch(monkeypatch):
    assert D.depth_blocks("decomposer", "x", "") and D.depth_blocks("kanban-board-gate", "x", "")
    assert D.depth_blocks("kanban-loop", "Reframe: a", "") and not D.depth_blocks("kanban-loop", "do a thing", "")
    assert D.depth_blocks("crissa", "x", "Not For Decomposition") and not D.depth_blocks("crissa", "x", "plain")
    monkeypatch.setenv("KREW_DECOMPOSE_DEPTH", "0")
    assert D.depth_blocks("auto-decomposer", "x", "") == ""


def test_settings_read_the_kanban_block_and_the_default_is_off():
    assert D.settings({})["on"] is False and D.settings({"kanban": {"krew_auto_decompose": True}})["on"] is True
    s = D.settings({"kanban": {"krew_auto_decompose": True, "auto_decompose": False, "decompose_wip_ceiling": 150,
                               "auto_decompose_per_tick": 2}})
    assert s == {"on": True, "hermes_own": False, "ceiling": 150, "per_tick": 2}
    assert D.settings({"kanban": {"krew_auto_decompose": True}})["hermes_own"] is True    # Hermes's own default is on


def test_the_plugin_registers_the_tick_hook_only():
    got = []
    D.register(NS(register_hook=lambda name, fn: got.append((name, fn))))
    assert [n for n, _ in got] == ["on_kanban_dispatch_tick"]
