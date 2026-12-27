#!/bin/bash
# Remove ClipShift from this Linux computer. Asks before deleting your projects, settings and AI
# models (the default answer keeps them). System packages (python, ffmpeg, git, deno, ollama) stay.
#
#   bash installer/linux/uninstall.sh [--yes] [--delete-projects] [--lang en|tr|ru] [--shortcut-dir DIR]

set -u
YES=0; DELETE_PROJECTS=0; LANG_CHOICE="auto"; SHORTCUT_DIR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) YES=1 ;;
    --delete-projects) DELETE_PROJECTS=1 ;;
    --lang) LANG_CHOICE="${2:-}"; shift ;;
    --shortcut-dir) SHORTCUT_DIR="${2:-}"; shift ;;
    *) echo "Unknown option: $1"; exit 2 ;;
  esac
  shift
done
if [ "$LANG_CHOICE" = "auto" ]; then
  case "$(printf '%s' "${LC_ALL:-${LANG:-}}" | cut -c1-2)" in
    tr) LANG_CHOICE="tr" ;;
    ru) LANG_CHOICE="ru" ;;
    *) LANG_CHOICE="en" ;;
  esac
fi
case "$LANG_CHOICE" in en|tr|ru) ;; *) LANG_CHOICE="en" ;; esac
# t "English" "Türkçe" "Русский"
t() {
  case "$LANG_CHOICE" in
    tr) printf '%s' "$2" ;;
    ru) printf '%s' "$3" ;;
    *) printf '%s' "$1" ;;
  esac
}
ok() { printf '  \033[32mOK\033[0m  %s\n' "$1"; }
ask() {
  if [ "$YES" = 1 ]; then [ "$2" = 1 ]; return; fi
  if [ "$2" = 1 ]; then hint="$(t '[Y/n]' '[E/h]' '[Д/н]')"; else hint="$(t '[y/N]' '[e/H]' '[д/Н]')"; fi
  printf '%s %s ' "$1" "$hint"
  read -r answer </dev/tty || answer=""
  answer="$(printf '%s' "$answer" | tr '[:upper:]' '[:lower:]')"
  if [ -z "$answer" ]; then [ "$2" = 1 ]; return; fi
  case "$answer" in e|evet|y|yes|д|да|Да|ДА|lf) return 0 ;; *) return 1 ;; esac
}

APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
[ -f "$APP_DIR/backend/cli.py" ] || { echo "$APP_DIR is not a ClipShift folder."; exit 1; }
cd "$HOME" || exit 1

echo
echo "$(t 'This removes ClipShift:' 'ClipShift kaldırılacak:' 'Будет удалён ClipShift:') $APP_DIR"
if [ "$YES" = 0 ]; then ask "$(t 'Continue?' 'Devam edilsin mi?' 'Продолжить?')" 0 || { echo "$(t 'Cancelled.' 'İptal edildi.' 'Отменено.')"; exit 0; }; fi

CONFIG_DIR="${SHARKYCLIPS_HOME:-$HOME/.sharkyclips}"
WORKSPACE="$APP_DIR/workspace"
PY="$APP_DIR/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3 2>/dev/null || true)"
custom=""
if [ -n "$PY" ]; then
  custom="$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1])).get("workspace_dir") or "")' "$CONFIG_DIR/config.json" 2>/dev/null || true)"
fi
[ -n "$custom" ] && WORKSPACE="${custom/#\~/$HOME}"
projects=0
if [ -d "$WORKSPACE" ]; then projects="$(find "$WORKSPACE" -mindepth 1 -maxdepth 1 -type d ! -name '_*' ! -name '.*' | wc -l | tr -d ' ')"; fi
delete_ws=0
if [ "$projects" -gt 0 ]; then
  size="$(du -sh "$WORKSPACE" 2>/dev/null | cut -f1)"
  echo "$(t "Your projects: $projects projects, $size ($WORKSPACE)" "Projeleriniz: $projects proje, $size ($WORKSPACE)" "Ваши проекты: $projects шт., $size ($WORKSPACE)")"
  if [ "$YES" = 1 ]; then delete_ws=$DELETE_PROJECTS
  elif ask "$(t 'Also DELETE these projects and rendered clips? (cannot be undone)' 'Projeler ve kesilmiş klipler de SİLİNSİN mi? (geri alınamaz)' 'Удалить также эти проекты и готовые клипы? (отменить нельзя)')" 0; then delete_ws=1; fi
fi
delete_cfg=0
if [ -d "$CONFIG_DIR" ] && [ "$YES" = 0 ] && ask "$(t "Delete your settings and learned title style ($CONFIG_DIR)?" "Ayarlar ve öğrenilmiş başlık tarzınız ($CONFIG_DIR) silinsin mi?" "Удалить настройки и изученный стиль заголовков ($CONFIG_DIR)?")" 0; then delete_cfg=1; fi
delete_models=0
if [ "$YES" = 0 ] && ask "$(t 'Delete the downloaded AI models (Whisper, Qwen 3.5)?' 'İndirilmiş yapay zekâ modelleri (Whisper, Qwen 3.5) silinsin mi?' 'Удалить скачанные модели ИИ (Whisper, Qwen 3.5)?')" 0; then delete_models=1; fi

command -v pkill >/dev/null 2>&1 && pkill -f "$APP_DIR/.venv/bin/python" 2>/dev/null
if [ -n "$SHORTCUT_DIR" ]; then
  desk="$SHORTCUT_DIR"
else
  desk="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
  [ -n "$desk" ] && [ "$desk" != "$HOME" ] || desk="$HOME/Desktop"
fi
apps="${SHORTCUT_DIR:-$HOME/.local/share/applications}"
# ClipForge = the name before 1.2.1 (launchers the app hasn't renamed yet)
for f in "$desk/ClipShift.desktop" "$desk/ClipForge.desktop" "$apps/clipshift.desktop" "$apps/clipforge.desktop"; do
  if [ -f "$f" ] && grep -q "$APP_DIR" "$f" 2>/dev/null; then rm -f "$f"; ok "$f"; fi
done
if [ "$delete_models" = 1 ]; then
  hub="${HF_HOME:-$HOME/.cache/huggingface}/hub"
  rm -rf "$hub"/models--*faster-whisper* "$hub"/models--mlx-community--whisper* 2>/dev/null
  if command -v ollama >/dev/null 2>&1; then
    for m in $(ollama list 2>/dev/null | awk 'NR>1 {print $1}' | grep '^qwen3.5:'); do ollama rm "$m" >/dev/null; done
  fi
  ok "$(t 'Models deleted' 'Modeller silindi' 'Модели удалены')"
fi
[ "$delete_cfg" = 1 ] && rm -rf "$CONFIG_DIR" && ok "$CONFIG_DIR"
# the settings folder before 1.2.1, if the app never moved it
[ "$delete_cfg" = 1 ] && [ -z "${SHARKYCLIPS_HOME:-}" ] && [ -d "$HOME/.clipforge" ] && rm -rf "$HOME/.clipforge"
[ "$delete_ws" = 1 ] && rm -rf "$WORKSPACE" && ok "$(t 'Projects deleted' 'Projeler silindi' 'Проекты удалены')"
if [ -d "$WORKSPACE" ] && [ "$projects" -gt 0 ] && [ "${WORKSPACE#"$APP_DIR"/}" != "$WORKSPACE" ]; then
  find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -path "$WORKSPACE" -exec rm -rf {} +
  echo "$(t "Your projects are still here: $WORKSPACE" "Projeleriniz duruyor: $WORKSPACE" "Ваши проекты остались здесь: $WORKSPACE")"
else
  rm -rf "$APP_DIR"
fi
ok "$(t 'ClipShift removed.' 'ClipShift kaldırıldı.' 'ClipShift удалён.')"
echo "$(t 'System packages were left installed (remove them with your package manager if you want).' 'Sistem paketleri yerinde bırakıldı (isterseniz paket yöneticinizle kaldırın).' 'Системные пакеты оставлены (при желании удалите их вашим пакетным менеджером).')"
