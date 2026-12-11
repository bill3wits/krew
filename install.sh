#!/usr/bin/env bash
# Krew's one guided install step, as a script: the same as `python3 scripts/krew-install.py init`.
# Arguments pass through to the installer: `bash install.sh` runs `init`; `bash install.sh init --help`
# or any other krew-install.py command runs that instead. Read scripts/krew-install.py first if you like.
set -e
cd "$(dirname "${BASH_SOURCE[0]}")"
PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "Krew's installer needs Python 3, and python3 is not installed here. Install Python 3, then run this again." >&2
  exit 1
fi
if [ "$#" -eq 0 ]; then
  set -- init
fi
exec "$PY" scripts/krew-install.py "$@"
