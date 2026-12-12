#!/usr/bin/env bash
# Give the tool its own Python inside ~/offline-clearance-blur/.python, so Perplexity's sandbox (which only sees
# this folder) can run .venv/bin/python without reading another install (miniconda, /usr/lib). Without this,
# Perplexity asks to run the command "outside the sandbox".
#
#   bash scripts/own_python.sh          # existing install: moves the packages over, no 3 GB re-download
#
# The installer calls it too. Uses uv (a single binary, kept in .tools/) to fetch a standalone CPython build.
set -euo pipefail
cd "$(dirname "$0")/.."
HERE="$PWD"
PYVER="${PYVER:-3.13}"
if [ -x .venv/bin/python ]; then
  PYVER="$(.venv/bin/python -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
  BASE="$(.venv/bin/python -c 'import sys; print(sys.base_prefix)')"
  case "$BASE" in "$HERE"/*) echo "Already self-contained: $BASE"; exit 0 ;; esac
  echo "Current venv uses Python $PYVER from $BASE (outside this folder). Moving it to its own Python."
fi

echo "==> uv (one binary, into .tools/)"
mkdir -p .tools
if [ ! -x .tools/uv ]; then
  ARCH="$(uname -m)"
  curl -fsSL "https://github.com/astral-sh/uv/releases/latest/download/uv-${ARCH}-unknown-linux-gnu.tar.gz" \
    | tar xz -C .tools --strip-components=1
fi

echo "==> Python $PYVER into .python/ (about 30 MB)"
export UV_PYTHON_INSTALL_DIR="$HERE/.python"
.tools/uv python install "$PYVER"
PY="$(ls -d "$HERE"/.python/cpython-"$PYVER".*/bin/python"$PYVER" | sort -V | tail -1)"
[ -x "$PY" ] || { echo "Python not found under .python/"; exit 1; }

echo "==> New .venv on that Python"
OLD=""
if [ -d .venv ]; then OLD=".venv.old-$(date +%s)"; mv .venv "$OLD"; fi
"$PY" -m venv --copies .venv
# If the copied binary can't find its libpython, use links instead: they point inside this folder, which is fine.
.venv/bin/python -c pass 2>/dev/null || { rm -rf .venv; "$PY" -m venv .venv; }
if [ -n "$OLD" ]; then
  echo "==> Moving installed packages over (torch, transformers, ...)"
  SP="lib/python$PYVER/site-packages"
  cp -a "$OLD/$SP/." ".venv/$SP/"
fi
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q --no-deps -e .   # re-creates .venv/bin/clearance-blur

echo "==> Check"
.venv/bin/python - <<PYEOF
import sys, encodings
assert sys.base_prefix.startswith("$HERE"), sys.base_prefix
print("Python", sys.version.split()[0], "from", sys.base_prefix)
PYEOF
if [ -n "$OLD" ]; then
  .venv/bin/clearance-blur presets >/dev/null && echo "clearance-blur OK"
  echo "Old venv kept in $OLD; delete it once a run works: rm -rf $HERE/$OLD"
fi
