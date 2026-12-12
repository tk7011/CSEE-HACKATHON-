#!/usr/bin/env bash
# One command to set up and start our service on macOS/Linux (or Git Bash). From the repo folder:
#
#     scripts/run_local.sh                       # install what is missing, then start on http://localhost:8000
#     SOLVER=stub scripts/run_local.sh           # placeholder solver (the basic plan)
#     PARSER=stub SOLVE_TIME_LIMIT_S=30 PORT=8001 scripts/run_local.sh
#     scripts/run_local.sh --setup-only          # install only
#
# What it does: makes .venv (once), installs planner/requirements.txt (ortools) and service/requirements.txt (pypdf),
# reads OPENAI_API_KEY from .env if it is not set yet, sets PYTHONUTF8=1, then runs python service/server.py.
set -euo pipefail
cd "$(dirname "$0")/.."   # the repo root

PYTHON=""
for candidate in python3 python; do
    if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
        PYTHON="$candidate"; break
    fi
done
[ -n "$PYTHON" ] || { echo "Python 3.10 or newer not found." >&2; exit 1; }

[ -x .venv/bin/python ] || [ -x .venv/Scripts/python.exe ] || { echo "Creating .venv ..."; "$PYTHON" -m venv .venv; }
VENV_PYTHON=.venv/bin/python
[ -x "$VENV_PYTHON" ] || VENV_PYTHON=.venv/Scripts/python.exe   # Git Bash on Windows
echo "Installing requirements (ortools, pypdf, ...) ..."
"$VENV_PYTHON" -m pip install --disable-pip-version-check -q -r planner/requirements.txt -r service/requirements.txt
"$VENV_PYTHON" -c "import ortools, pypdf; print('ortools', ortools.__version__, '| pypdf', pypdf.__version__)"
[ "${1:-}" = "--setup-only" ] && { echo "Setup done."; exit 0; }

if [ -z "${OPENAI_API_KEY:-}" ] && [ -f .env ]; then
    OPENAI_API_KEY="$(sed -n 's/^[[:space:]]*OPENAI_API_KEY[[:space:]]*=[[:space:]]*"\{0,1\}\([^"[:space:]]*\)"\{0,1\}[[:space:]]*$/\1/p' .env | tail -1)"
    export OPENAI_API_KEY
fi
[ -n "${OPENAI_API_KEY:-}" ] || echo "WARNING: OPENAI_API_KEY is not set (nor in .env): the real parser cannot call OpenAI." >&2
export PYTHONUTF8=1 SOLVER="${SOLVER:-real}" PARSER="${PARSER:-real}" SOLVE_TIME_LIMIT_S="${SOLVE_TIME_LIMIT_S:-60}" PORT="${PORT:-8000}"
echo "Starting on http://localhost:$PORT  (SOLVER=$SOLVER, PARSER=$PARSER, $SOLVE_TIME_LIMIT_S s per solve)"
exec "$VENV_PYTHON" service/server.py
