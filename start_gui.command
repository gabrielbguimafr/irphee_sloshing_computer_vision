#!/usr/bin/env bash
# slosh - STARTS THE GRAPHICAL INTERFACE (macOS: double-click this file in Finder)
# Same as start_gui.sh; the first run prepares the environment (a few minutes, needs internet).
cd "$(dirname "$0")" && exec bash ./start_gui.sh "$@"
