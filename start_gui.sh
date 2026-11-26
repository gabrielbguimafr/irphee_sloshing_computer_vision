#!/usr/bin/env bash
# ======================================================================
#  slosh - STARTS THE GRAPHICAL INTERFACE (Linux / macOS)
#
#  Usage:  ./start_gui.sh             (or: bash start_gui.sh)
#          ./start_gui.sh <folder>    opens directly in an experiment folder
#
#  The first time, it prepares everything by itself (creates the .venv
#  folder and installs the program with the interface). This takes a few
#  minutes and needs internet. Afterwards the window opens right away.
#
#  Requirement: Python 3.10 or newer.
# ======================================================================
set -e
cd "$(dirname "$0")"

VENV_PY=".venv/bin/python"

if [ ! -x "$VENV_PY" ]; then
    echo "=============================================================="
    echo " slosh - first run: preparing the environment"
    echo " This only happens once and may take a few minutes."
    echo "=============================================================="
    PY=""
    for cand in python3 python; do
        if command -v "$cand" >/dev/null 2>&1 &&
           "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
            PY="$cand"; break
        fi
    done
    if [ -z "$PY" ]; then
        echo "Python 3.10 or newer was not found. Install it and run this file again:"
        echo "  macOS:          https://www.python.org/downloads/  (or: brew install python)"
        echo "  Debian/Ubuntu:  sudo apt install python3 python3-venv"
        echo "  Fedora:         sudo dnf install python3"
        exit 1
    fi
    echo "[1/2] Creating the Python environment in .venv ..."
    if ! "$PY" -m venv .venv; then
        rm -rf .venv
        echo
        echo "The Python environment could not be created."
        echo "On Debian/Ubuntu the venv module is a separate package:  sudo apt install python3-venv"
        exit 1
    fi
fi

if ! "$VENV_PY" -c "import slosh.gui.app, PySide6, cv2, scipy, matplotlib, tomlkit, av" >/dev/null 2>&1; then
    echo "[2/2] Installing slosh and the interface dependencies ..."
    "$VENV_PY" -m pip install --upgrade pip --quiet
    "$VENV_PY" -m pip install -e ".[gui]"
fi

exec "$VENV_PY" -m slosh.gui "$@"
