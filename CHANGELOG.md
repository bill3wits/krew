# Changelog

krew's public releases, newest first. krew is released with the same version number as Crissa.

**How this file is kept.** Each release adds one `## <version> (<date>)` entry at the top before it is cut, saying
what a person running krew will notice, in plain words. `VERSION` names the release; `tests/test_docs_current.py`
(run by CI on every push) refuses a tree whose `VERSION` has no entry here, a docs page missing from
`docs/README.md`, or a link in the docs that leads nowhere.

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
