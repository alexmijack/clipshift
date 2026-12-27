#!/bin/bash
# ClipShift launcher for macOS: opens ClipShift in your browser.
# ClipShift runs while this Terminal window is open; close it to stop ClipShift.
cd "$(dirname "$0")/../.." || exit 1
APP_DIR="$(pwd)"
# A new Terminal window doesn't always have Homebrew on its PATH (fresh Apple Silicon Macs):
# without this, FFmpeg, Git and Deno from the installer wouldn't be found.
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  if [ -x "$b" ]; then eval "$("$b" shellenv)"; break; fi
done
export PATH="$HOME/.deno/bin:$PATH"
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  echo "ClipShift is not installed yet. Run: bash install.sh"
  echo "ClipShift henüz kurulmadı. Çalıştırın: bash install.sh"
  echo "ClipShift ещё не установлен. Запустите: bash install.sh"
  read -r -p "Press Enter to close" _
  exit 1
fi
printf '\033]0;ClipShift\007'
# Absolute paths: the uninstaller finds (and stops) this process by its command line.
"$APP_DIR/.venv/bin/python" "$APP_DIR/backend/cli.py" launch || read -r -p "Press Enter to close" _
