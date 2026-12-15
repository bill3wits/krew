"""krew-decompose: the board's decomposer with two guards (it replaced Hermes patches 70 and 75, part L8 step 2c).

Why: with three worker slots one board once carried 315 open cards, 218 of a day's 479 new cards from the decomposer
(the ceiling), and the decomposer re-split its own children into chains six deep (the depth rule).

How: Hermes fires `on_kanban_dispatch_tick` once per board per dispatcher tick, after the dispatch lock is released
(observer-only, a failure is swallowed). This plugin runs the decomposer from there with Hermes's own public functions
(`list_triage_ids`, `decompose_task`, `specify_triage_task`). Settings, all in the default profile's `kanban:` block:
    krew_auto_decompose: false        # the switch; Hermes's own `auto_decompose` stays false beside it
    decompose_wip_ceiling: 150        # cards in flight (todo / ready / running / review / triage) at which a board is skipped; 0 = off
    auto_decompose_per_tick: 1        # Hermes's own key: how many cards one tick may send to the decomposer
Kill the depth rule alone: KREW_DECOMPOSE_DEPTH=0.

What differs from the patches: the children of a decomposed card are dispatched on the NEXT tick (Hermes's own
auto-decomposer runs just before the dispatch; a tick hook runs just after it)."""
from __future__ import annotations

import contextlib
import logging
import os
import threading

logger = logging.getLogger("krew-decompose")

# Work IN FLIGHT: never the parks (blocked / scheduled), which do not compete for a slot.
OPEN_STATUSES = ("todo", "ready", "running", "review", "triage")
NO_FANOUT_CREATORS = frozenset({"auto-decomposer", "decomposer", "kanban-board-gate", "ms-trail"})
AUTHOR = "auto-decomposer"

_busy = threading.Lock()
_held: set = set()
_said: set = set()


def depth_blocks(created_by, title, body) -> str:
    """Why this triage card must not be split (it is promoted whole instead), or ''."""
    if os.environ.get("KREW_DECOMPOSE_DEPTH", "1").strip().lower() in ("0", "off", "false", "no"):
        return ""
    by = str(created_by or "").strip().lower()
    if by in NO_FANOUT_CREATORS:
        return f"created by {by}"
    if by == "kanban-loop" and str(title or "").strip().lower().startswith("reframe:"):
        return "a kanban-loop reframe"
    if "not for decomposition" in str(body or "").lower():
        return "marked Not for decomposition"
    return ""


def settings(cfg) -> dict:
    """(switch, hermes_own, ceiling, per_tick) from a loaded config dict."""
    k = (cfg.get("kanban") if isinstance(cfg, dict) else None) or {}

    def num(key, default):
        try:
            return int(k.get(key, default) or 0)
        except (TypeError, ValueError):
            return default
    return {"on": k.get("krew_auto_decompose") is True, "hermes_own": k.get("auto_decompose", True) is not False,
            "ceiling": num("decompose_wip_ceiling", 0), "per_tick": max(1, num("auto_decompose_per_tick", 1))}


def _say_once(key, msg) -> None:
    if key not in _said:
        _said.add(key)
        logger.warning("krew-decompose: %s", msg)


def count_open(conn) -> int:
    marks = ",".join("?" for _ in OPEN_STATUSES)
    row = conn.execute(f"SELECT COUNT(*) FROM tasks WHERE status IN ({marks})", OPEN_STATUSES).fetchone()
    return int(row[0] if row else 0)


def run_board(slug, s, api) -> dict:
    """One board, one tick. `api` carries Hermes's functions (so a test can pass fakes). Returns what happened."""
    out = {"held": False, "promoted": [], "decomposed": [], "failed": []}
    ceiling = s["ceiling"]
    if ceiling > 0:
        try:
            with api.connect_closing() as conn:
                open_n = count_open(conn)
        except Exception:  # noqa: BLE001 - an unreadable board is not held
            open_n = 0
        if open_n >= ceiling:
            out["held"] = True
            if slug not in _held:
                _held.add(slug)
                logger.info("krew-decompose [%s]: %d open cards >= decompose_wip_ceiling %d; holding decomposition "
                            "until completions bring it under", slug, open_n, ceiling)
            return out
        if slug in _held:
            _held.discard(slug)
            logger.info("krew-decompose [%s]: %d open cards < ceiling %d; resuming", slug, open_n, ceiling)
    attempted = 0
    try:
        ids = api.list_triage_ids()
    except Exception as exc:  # noqa: BLE001
        logger.debug("krew-decompose: list_triage_ids failed on board %s (%s)", slug, exc)
        return out
    for tid in ids:
        try:
            with api.connect_closing() as conn:
                task = api.get_task(conn, tid)
            why = depth_blocks(task.created_by, task.title, task.body) if task is not None else ""
            if why:                                    # no slot, no model call
                with api.connect_closing() as conn:
                    ok = api.specify_triage_task(conn, task.id, author=AUTHOR)
                if ok:
                    out["promoted"].append(tid)
                    logger.info("krew-decompose [%s]: %s promoted whole, not split (%s)", slug, tid, why)
                continue
            if attempted >= s["per_tick"]:
                continue
            attempted += 1
            res = api.decompose_task(tid, author=AUTHOR)
            if res.ok:
                out["decomposed"].append(tid)
                logger.info("krew-decompose [%s]: %s -> %s", slug, tid,
                            f"{len(res.child_ids)} children" if res.fanout and res.child_ids else "single task (no fanout)")
            else:
                out["failed"].append((tid, res.reason))
                logger.debug("krew-decompose [%s]: %s skipped: %s", slug, tid, res.reason)
        except Exception:  # noqa: BLE001
            logger.exception("krew-decompose: crashed on %s; left as it was", tid)
    return out


class _Hermes:
    """Hermes's own public functions, imported when the first tick needs them."""

    def __init__(self):
        from hermes_cli import kanban_db as kb
        from hermes_cli import kanban_db_connect as kbc
        from hermes_cli import kanban_decompose as dec
        self.kb, self.kbc, self.dec = kb, kbc, dec
        self.connect_closing = kbc.connect_closing
        self.get_task = kb.get_task
        self.specify_triage_task = kb.specify_triage_task
        self.list_triage_ids = dec.list_triage_ids
        self.decompose_task = dec.decompose_task

    def scope(self, slug):
        stack = contextlib.ExitStack()
        try:        # the aux model's credentials come from the launch profile; Hermes's own auto-decomposer enters the same scope
            from gateway.kanban_watchers_dispatcher import _default_profile_secret_scope
            stack.enter_context(_default_profile_secret_scope())
        except ImportError:
            pass
        pin = getattr(self.kb, "pin_first_board_resolution", None)
        if pin is not None:
            stack.enter_context(pin())
        stack.enter_context(self.kb.scoped_current_board(slug))
        return stack


def on_tick(board=None, outcome="ok", dry_run=False, **_ignored) -> None:
    """The dispatcher-tick hook. Returns nothing; never raises."""
    try:
        if dry_run or outcome == "skipped_locked" or not board:
            return
        from hermes_cli.config import load_config_readonly
        s = settings(load_config_readonly())
        if not s["on"]:
            return
        if s["hermes_own"]:
            _say_once("both", "kanban.auto_decompose is true: Hermes's own decomposer runs, so the ceiling and the depth rule "
                              "do not apply and this plugin stands aside. Set kanban.auto_decompose: false.")
            return
        if not _busy.acquire(blocking=False):
            return
        try:
            api = _Hermes()
            with api.scope(board):
                run_board(board, s, api)
        finally:
            _busy.release()
    except Exception:  # noqa: BLE001 - an observer never breaks the dispatcher
        logger.exception("krew-decompose: tick failed")


def register(ctx) -> None:
    ctx.register_hook("on_kanban_dispatch_tick", on_tick)
