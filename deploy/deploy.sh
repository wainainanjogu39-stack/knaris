#!/usr/bin/env bash
# KNARIS deploy for Linux/macOS. Uses the python3 that ships with the OS - installs nothing.
cd "$(dirname "$0")" || exit 1
if command -v python3 >/dev/null 2>&1; then exec python3 deploy.py "$@"; fi
echo "python3 was not found on this system. On Windows use deploy.bat instead." >&2; exit 1
