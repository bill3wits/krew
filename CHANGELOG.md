# Changelog

krew's public releases, newest first. krew is released with the same version number as Crissa.

**How this file is kept.** Each release adds one `## <version> (<date>)` entry at the top before it is cut, saying
what a person running krew will notice, in plain words. `VERSION` names the release; `tests/test_docs_current.py`
(run by CI on every push) refuses a tree whose `VERSION` has no entry here, a docs page missing from
`docs/README.md`, or a link in the docs that leads nowhere.

## 2.0.2 (2026-12-31)

krew's version follows Crissa's. This release keeps krew's version in step with Crissa 2.0.2 (Build 32). In Crissa itself, the Control Panel adds a self-contained Krew tab with a per-row VRAM fit solver and context-window shrink hints for choosing a Crew brain beside Ops (`CRISSA_KREW_VRAM_FIT`).

### Known not to work yet

- The one-off team has not been watched on a real board and a real card.
- The closing test of one job that uses both packs has not been run on the cut.

## 2.0.1 (2026-12-30)

krew's version follows Crissa's.

- **No idle front-door profile on a fresh install.** `krew-install.py init` no longer creates the idle front-door profile `crissa` or its failing watch cron on a fresh install. An existing `crissa` profile is still kept current. Set `KREW_INIT_CRISSA_PROFILE=1` to create the profile on a fresh install.
- **Pre-push hook asks the remote for held tips.** The pre-push hook now asks the remote it pushes to which tips it already holds, so commits the remote already has are not re-scanned. Set `KREW_PREPUSH_ASK_REMOTE=0` to turn that off.

### Known not to work yet

- The one-off team has not been watched on a real board and a real card.
- The closing test of one job that uses both packs has not been run on the cut.
- The fresh-install change and the pre-push remote check have not been run against a live install cut yet.

## 2.0.0 (2026-12-24)

krew's version follows Crissa's. That release changes nothing in what krew does: it keeps krew's number in step with Crissa 2.0.0. In Crissa itself, one door now joins the core to krew (krew's brain unit, port and model setting are named in one place).

### Known not to work yet

- The one-off team has not been watched on a real board and a real card.
- The closing test of one job that uses both packs has not been run on the cut.

## 1.0.29 (2026-12-16)

krew's version follows Crissa's.

- **Hermes 1.0.0-53 is the tested version.** The tested list now has a second entry, Hermes 1.0.0-53, and fresh
  installs clone it; a 0.21.4 checkout is offered the update. Krew's update check and pull routine work from that list
  only, and make no network call of their own. The set of changes krew carries on Hermes shrank from 16 to 7: nine
  became settings or small plugins of krew's own, and the seven that stay each say why and have a test file. `krew-hermes-update.py
  candidate` tries the series on a newer Hermes without installing it.
- **Every outbound call from Hermes is off by default.** Five settings in every profile turn the update check, plugin
  lookups, the launch-time dependency sync and the like off; a `hermes` started by hand in a plain shell follows them too.
  Anything that must reach the network is a one-off, permitted by you.
- **Web search is krew's own plugin.** The SearXNG query guard moved out of Hermes into `plugins/krew-searxng`; an
  install made before this runs `scripts/krew_search_migrate.py` once (dry run first, a backup kept) to move its
  profiles over. It is a script you run, not part of the installer yet.
- **A one-off team from one file** (`crew/scripts/krew-oneoff.py`: check, up, run, watch, gather, down). New: nothing
  starts it by itself. It has a worker limit, a heat stop and a time limit, and it makes its board quiet. It is tested
  against stand-ins only; it has had no watched trial on a real board.
- **The board's auto-splitter is krew's plugin** (`krew-decompose`), new and off unless `kanban.krew_auto_decompose` is
  set.
- **Fixes.** Hermes's own Bot Desktop test passes again with patch 210; the panel, janitor and rails copies of the
  settings module follow the plugins' copy; several tests that had gone stale follow these changes; the Tier 0 parity test again
  compares the shipped policy with the earlier one (the rules, including the block on a shell and a code runner for
  the front-door profile, are unchanged).

## 1.0.28 (2026-12-11)

krew's version follows Crissa's.

- **Crew first, Ops behind it.** Every profile that does work now carries a fallback: when krew's own brain (Crew) is
  not loaded, the work goes to the brain Crissa is using (Ops), first through the kit's small hop, so Priority Speech
  can hold it while the agent speaks, then direct. The front-door profile uses Ops. A profile kept from an earlier
  install takes the fallback when `krew-install.py init` is run again. This is proved with stand-in servers; it has
  not yet been run with a real team on a real card.
- **The pack says what it needs.** The panel manifest names the graphics card krew's own brain needs and where that
  brain is, so Crissa's Control Panel can decide on the press whether Crew fits or the pack shares Ops.
- **`install.sh` at the top of the repository** runs the installer (`scripts/krew-install.py`, `init` by default), for
  the Crissa kit's pack Download.
- **The pack's documents are found after an install.** The knowledge entry pointed at the folder the pack was unpacked
  in; it now points at a copy of the docs and skills in krew's own home.
- **The daily report's disk row** reads `KREW_DATA_MOUNT` or krew's own home, not a fixed `/data`.
- **The manifest names the voices krew's members speak with,** so the kit's voice-prints routine records them.
- **For people who push:** the pre-push hook reads only the commits the remote lacks, so a new tag on public history
  passes.

## 1.0.27 (2026-12-09)

krew's version follows Crissa's.

- **Install on a fresh Hermes no longer leaves krew's plugins off.** A new Hermes config already has a `plugins:`
  section that holds only its timeouts. `krew-install.py init` added a second `plugins:` section at the end of the
  file; Hermes read that as a formatting error, ran on its default settings and loaded none of krew's plugins. Init now
  puts the list under the one `plugins:` section and keeps every other line and comment as it was.

## 1.0.26 (2026-12-07)

krew's version follows Crissa's. This release is the fixes found by marrying krew to a fresh Crissa install.

- **Install no longer stops with "NOT done" on the environment check.** The check that reads the Hermes environment's
  pinned packages failed with a missing-name error in every real install; it is now given the Hermes folder and runs.
- **The Wall's Control Panel tiles match the machine.** `krew-install.py` now runs its marry step before it writes the
  panel tiles, so the tiles name the gateway unit and API port it chose and krew's own dashboard (`krew-dashboard.service`,
  port 9129). It no longer adds engine tiles or stack members beside the agent's own brain. A later hand-run
  `krew-panel-tiles write` keeps those choices (they are saved in `panel-tiles-resolved.json` in krew's home).
- **The example config leaves the gateway and dashboard keys to the installer.** They were pinned to Hermes' default
  units and ports; they are now commented out, to be set only for a gateway or dashboard of your own.
- **The Wall plugin's verbs match the kit's.** It gains `wall_announce` (a line for the room, queued behind what the
  agent is saying), finds the player from `CRISSA_PLAYER` or the install's port offset, and checks that a number such as
  a time limit is a number. A test fails if the plugin's copy and the kit's list drift apart.

## 1.0.25 (2026-12-04)

Released with Crissa 1.0.25; installed separately from Crissa.

- Machine paths are gone from krew's source and tests.

## 1.0.24 (2026-12-04)

Released with Crissa 1.0.24; installed separately from Crissa.

- The docs are checked on every push: `tests/test_docs_current.py` refuses a `VERSION` with no entry here, a docs
  page missing from `docs/README.md`, or a link in the docs that leads nowhere.
- The README has a Documentation section, and says plainly that the Crissa kit does not carry krew.

## 1.0.23 (2026-11)

The first public release since 1.0.7; krew's version follows Crissa's.

- **Licence.** krew is now under the Apache License 2.0 with its own `NOTICE` (versions 1.0.0 to 1.0.7 were MIT).
- **Change the brain of an existing install.** `krew-install.py brain show | set` lays one endpoint (a base URL and a
  model id) over every profile.
- **Take krew's endpoint offer back from the Wall.** `krew-install.py unmarry` removes the offer krew's install
  wrote into the Wall's `endpoints.d`.
- **Your own sections in the Daily** from `$KREW_HOME/daily.d`.
- **The Control Panel stack.** krew's panel manifest names its brains and its gateway in start order, so the Wall can
  bring them up in order.
- **The front door restarts her own gateway** from her chat, with no ask; the install gives her exactly that one
  command.
- **The dashboard and render studio on a krew-only machine** find their own launcher, ports and recipes.
- **Docs.** A docs index (`docs/README.md`) and this changelog.

## 1.0.7 (2026-11-02)

- The crew's memory and web search run on this machine, installed by init (`--no-memory`, `--no-search` leave them
  out).
- The docs index uses the same small embedding model as Crissa's knowledge index, and each reads the other.
- A skill builder and a tool builder.
- krew's own All OS Off / On: shut a machine running krew alone down completely, and bring back what was running.

## 1.0.0 to 1.0.6 (2026-10-24 to 2026-11-01)

The first public releases, beside Crissa 1.0.0 to 1.0.6. Their notes are on the repository's Releases page.
