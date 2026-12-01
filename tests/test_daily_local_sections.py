"""krew Daily: a person's own sections in $KREW_HOME/daily.d (2026-11-08). Shipped sections stay what every install can read; a business's own
lives in the person's folder."""
from __future__ import annotations

import datetime as dt
import sys
import textwrap
from pathlib import Path

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "crew" / "lib"))
import krew_daily as D  # noqa: E402

OK = textwrap.dedent('''
    from krew_daily import slip, fact

    def a_store_sales(now, since, s):
        return slip("store-sales", "ok", "2 paid today", ran_at=now, facts=[fact("store sales paid today", 2, now, now)])

    def a_drill(now, since, s):
        return slip("drill", "warn", "last night's drill did not run", ran_at=now)

    ADAPTERS = [a_store_sales, a_drill]
''')


@pytest.fixture
def home(tmp_path, monkeypatch):
    d = tmp_path / "daily.d"
    d.mkdir()
    monkeypatch.setenv("KREW_DAILY_D", str(d))
    monkeypatch.delenv("KREW_DAILY_LOCAL", raising=False)
    return d


def test_his_sections_load_and_the_shipped_ones_are_unchanged(home):
    (home / "store.py").write_text(OK)
    fns, bad = D.local_adapters()
    assert [f.__name__ for f in fns] == ["a_store_sales", "a_drill"] and bad == []
    assert "a_store_sales" not in {f.__name__ for f in D.ADAPTERS}                 # krew itself never carries a store's report


def test_a_broken_file_is_a_named_section_not_a_lost_page(home):
    (home / "a_bad.py").write_text("import nothing_here_exists\nADAPTERS = []\n")
    (home / "b_empty.py").write_text("x = 1\n")
    (home / "c_notfn.py").write_text("ADAPTERS = [1, 2]\n")
    (home / "d_ok.py").write_text(OK)
    fns, bad = D.local_adapters()
    by = {b["routine"]: b for b in bad}
    assert set(by) == {"daily.d/a_bad.py", "daily.d/b_empty.py", "daily.d/c_notfn.py"}
    assert by["daily.d/a_bad.py"]["status"] == "unknown" and "ModuleNotFoundError" in by["daily.d/a_bad.py"]["headline"]
    assert by["daily.d/b_empty.py"]["status"] == "warn" and by["daily.d/b_empty.py"]["broken"]
    assert [f.__name__ for f in fns] == ["a_store_sales", "a_drill"]


def test_the_kill_switch_and_a_missing_folder(home, monkeypatch, tmp_path):
    (home / "store.py").write_text(OK)
    monkeypatch.setenv("KREW_DAILY_LOCAL", "0")
    assert D.local_adapters() == ([], [])
    monkeypatch.delenv("KREW_DAILY_LOCAL")
    monkeypatch.setenv("KREW_DAILY_D", str(tmp_path / "nowhere"))
    assert D.local_adapters() == ([], [])


def test_build_puts_his_sections_and_the_named_failures_on_the_page(home, monkeypatch, tmp_path):
    import collections
    import test_krew_daily as K                      # its hermetic Sources: every source inside tmp, nothing of the live machine read
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(D.shutil, "disk_usage", lambda p: usage(100 * 2**30, 50 * 2**30, 50 * 2**30))
    (home / "store.py").write_text(OK)
    (home / "bad.py").write_text("raise RuntimeError('boom')\n")
    page = D.build(dt.datetime(2026, 11, 8, 6, 0), K._src(tmp_path))
    blob = str(page)
    assert "store-sales" in blob and "2 paid today" in blob and "drill" in blob and "daily.d/bad.py" in blob and "RuntimeError" in blob
    monkeypatch.setenv("KREW_DAILY_LOCAL", "0")
    off = str(D.build(dt.datetime(2026, 11, 8, 6, 0), K._src(tmp_path)))
    assert "2 paid today" not in off and "daily.d/bad.py" not in off
