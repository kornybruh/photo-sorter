#!/bin/bash
# macOS double-click launcher (the .command twin of run_sorter.bat).
# First run makes a private Python environment next to the app and installs
# Flask + Pillow into it -- Homebrew/macOS Python refuses system-wide pip
# installs, so this keeps it self-contained. Later runs just start the app.
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 isn't installed. Get it from https://www.python.org/downloads/macos/ and run this again."
  read -r -p "Press Enter to close..." _
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "First run: setting things up (one time only)..."
  python3 -m venv .venv || { read -r -p "Setup failed. Press Enter to close..." _; exit 1; }
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt || { read -r -p "Install failed. Press Enter to close..." _; exit 1; }
fi

.venv/bin/python web_sorter.py
read -r -p "Stopped. Press Enter to close..." _
