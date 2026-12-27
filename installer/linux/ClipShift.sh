#!/bin/bash
# ClipShift launcher for Linux: opens ClipShift in your browser.
# ClipShift runs while this terminal window is open; close it to stop ClipShift.
cd "$(dirname "$0")/../.." || exit 1
APP_DIR="$(pwd)"
# Tools installed by install.sh that a desktop session may not have on its PATH yet:
export PATH="$HOME/.deno/bin:$HOME/.local/bin:$PATH"
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  echo "ClipShift is not installed yet. Run: bash install.sh"
  echo "ClipShift henüz kurulmadı. Çalıştırın: bash install.sh"
  echo "ClipShift ещё не установлен. Запустите: bash install.sh"
  read -r -p "Press Enter to close / Kapatmak için Enter / Нажмите Enter, чтобы закрыть" _
  exit 1
fi
printf '\033]0;ClipShift\007'
# Absolute paths: the uninstaller finds (and stops) this process by its command line.
"$APP_DIR/.venv/bin/python" "$APP_DIR/backend/cli.py" launch || read -r -p "ClipShift stopped. Press Enter to close" _
