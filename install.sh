#!/bin/bash
# ClipShift installer for macOS (13 or newer, Apple Silicon and Intel) and Linux (64-bit).
#
#   bash install.sh            (from the ClipShift folder, or on its own: it then downloads
#                               ClipShift into ~/ClipShift first)
#
# Shows what it will install, asks once, then installs the system tools (Homebrew on macOS;
# apt-get / dnf / pacman / zypper / apk on Linux), Python 3.11-3.13, FFmpeg, Git, Deno or Node,
# Ollama, the Python packages (in ClipShift/.venv), the AI models, and launchers:
#   macOS: ClipShift.command on the Desktop and ClipShift.app in ~/Applications;
#   Linux: ClipShift in the app menu and a shortcut on the Desktop.
#
# Options: --yes (don't ask)  --dry-run  --lang en|tr|ru  --install-dir DIR  --no-models
#          --no-shortcuts  --shortcut-dir DIR (testing)  --no-launch

set -u
REPO_URL="https://github.com/alexmijack/clipshift.git"

YES=0; DRY=0; LANG_CHOICE="auto"; INSTALL_DIR=""; NO_MODELS=0; NO_SHORTCUTS=0; SHORTCUT_DIR=""; NO_LAUNCH=0
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) YES=1 ;;
    --dry-run) DRY=1 ;;
    --lang) LANG_CHOICE="${2:-}"; shift ;;
    --install-dir) INSTALL_DIR="${2:-}"; shift ;;
    --no-models) NO_MODELS=1 ;;
    --no-shortcuts) NO_SHORTCUTS=1 ;;
    --shortcut-dir) SHORTCUT_DIR="${2:-}"; shift ;;
    --no-launch) NO_LAUNCH=1 ;;
    *) echo "Unknown option: $1"; exit 2 ;;
  esac
  shift
done

OS_NAME="$(uname -s 2>/dev/null || echo unknown)"
case "$OS_NAME" in
  Darwin) PLATFORM=macos ;;
  Linux) PLATFORM=linux ;;
  *)
    printf 'ClipShift install.sh is for macOS and Linux (found: %s).\n' "$OS_NAME"
    printf 'On Windows, download ClipShift-Setup.exe from the release page: https://github.com/alexmijack/clipshift/releases/latest\n'
    exit 1 ;;
esac
ARCH="$(uname -m 2>/dev/null || echo unknown)"

case "$LANG_CHOICE" in
  auto)
    loc=""
    if [ "$PLATFORM" = macos ]; then
      loc="$(defaults read -g AppleLanguages 2>/dev/null | tr -d ' ",()\n' | cut -c1-2)"
    fi
    [ -n "$loc" ] || loc="$(printf '%s' "${LC_ALL:-${LANG:-}}" | cut -c1-2)"
    case "$loc" in
      tr) LANG_CHOICE="tr" ;;
      ru) LANG_CHOICE="ru" ;;
      *) LANG_CHOICE="en" ;;
    esac ;;
esac
case "$LANG_CHOICE" in en|tr|ru) ;; *) LANG_CHOICE="en" ;; esac

# t "English" "Türkçe" "Русский"
t() {
  case "$LANG_CHOICE" in
    tr) printf '%s' "$2" ;;
    ru) printf '%s' "$3" ;;
    *) printf '%s' "$1" ;;
  esac
}

c_cyan=$'\033[36m'; c_green=$'\033[32m'; c_yellow=$'\033[33m'; c_red=$'\033[31m'; c_dim=$'\033[2m'; c_off=$'\033[0m'
step() { printf '\n%s[%s/%s] %s%s\n' "$c_cyan" "$1" "$2" "$3" "$c_off"; }
ok() { printf '  %sOK%s  %s\n' "$c_green" "$c_off" "$1"; }
warn() { printf '  %s!%s   %s\n' "$c_yellow" "$c_off" "$1"; }
fail() {
  printf '\n%s%s%s\n  %s\n' "$c_red" "$(t 'Setup could not finish:' 'Kurulum tamamlanamadı:' 'Не удалось завершить установку:')" "$c_off" "$1"
  exit 1
}
ask() {  # ask "question" default(1=yes)
  if [ "$YES" = 1 ]; then return 0; fi
  if [ "$2" = 1 ]; then hint="$(t '[Y/n]' '[E/h]' '[Д/н]')"; else hint="$(t '[y/N]' '[e/H]' '[д/Н]')"; fi
  printf '%s %s ' "$1" "$hint"
  read -r answer </dev/tty || answer=""
  answer="$(printf '%s' "$answer" | tr '[:upper:]' '[:lower:]')"
  if [ -z "$answer" ]; then [ "$2" = 1 ]; return; fi
  case "$answer" in e|evet|y|yes|д|да|Да|ДА|lf) return 0 ;; *) return 1 ;; esac
}

have() { command -v "$1" >/dev/null 2>&1; }

# ------------------------------------------------------------------ where is ClipShift?
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || echo "")"
LOCAL=0
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/backend/cli.py" ]; then
  LOCAL=1
  APP_DIR="$SCRIPT_DIR"
else
  APP_DIR="${INSTALL_DIR:-$HOME/ClipShift}"
fi
VENV="$APP_DIR/.venv"
VPY="$VENV/bin/python"

printf '\n  %sClipShift%s  -  %s\n' "$c_yellow" "$c_off" "$(t 'Free, local, AI-powered Shorts clipper for streamers' 'Yayıncılar için ücretsiz, yerel, yapay zekâlı Shorts kesici' 'Бесплатный локальный ИИ-клиппер Shorts для стримеров')"
printf '  %s%s%s%s\n\n' "$c_dim" "$(t 'Install folder: ' 'Kurulum klasörü: ' 'Папка установки: ')" "$APP_DIR" "$c_off"

# ------------------------------------------------------------------ detection
echo "$(t 'Checking your computer...' 'Bilgisayarınız kontrol ediliyor...' 'Проверяем компьютер...')"

SUDO=""
CAN_SUDO=1
if [ "$PLATFORM" = linux ] && [ "$(id -u)" != 0 ]; then
  if have sudo; then SUDO="sudo"; else CAN_SUDO=0; fi
fi
PKG=""
if [ "$PLATFORM" = linux ]; then
  for pm in apt-get dnf pacman zypper apk; do
    if have "$pm"; then PKG="$pm"; break; fi
  done
fi
BREW=""
if [ "$PLATFORM" = macos ]; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew "$(command -v brew 2>/dev/null)"; do
    if [ -n "$b" ] && [ -x "$b" ]; then BREW="$b"; break; fi
  done
  if [ -n "$BREW" ]; then eval "$("$BREW" shellenv)"; fi
fi

py_ok() {  # prints the version if $1 is Python 3.11-3.13
  v="$("$1" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)" || return 1
  case "$v" in 3.11.*|3.12.*|3.13.*) echo "$v"; return 0 ;; esac
  return 1
}
find_python() {
  cands="python3.12 python3.11 python3.13 python3"
  if [ "$PLATFORM" = macos ] && [ -n "$BREW" ]; then
    cands="$("$BREW" --prefix 2>/dev/null)/bin/python3.12 $cands"
  fi
  for p in $cands; do
    c="$(command -v "$p" 2>/dev/null)" || continue
    case "$c" in /*) ;; *) continue ;; esac
    if py_ok "$c" >/dev/null; then echo "$c"; return 0; fi
  done
  return 1
}
# Homebrew's plain `ffmpeg` has no libass / freetype (no captions, bleeps or covers): use `ffmpeg-full`
# (keg-only; ClipShift puts it first on PATH by itself) unless the ffmpeg here can draw subtitles.
full_ffmpeg() {
  for d in /opt/homebrew/opt/ffmpeg-full/bin /usr/local/opt/ffmpeg-full/bin; do
    if [ -x "$d/ffmpeg" ]; then echo "$d/ffmpeg"; return 0; fi
  done
  return 1
}
ffmpeg_ok() { full_ffmpeg >/dev/null || { have ffmpeg && have ffprobe && ffmpeg -hide_banner -filters 2>/dev/null | grep -q ' ass '; }; }

VENV_VERSION=""
if [ -x "$VPY" ]; then VENV_VERSION="$(py_ok "$VPY")" || VENV_VERSION=""; fi
PYTHON=""
if [ -z "$VENV_VERSION" ]; then PYTHON="$(find_python || true)"; fi
TO_INSTALL=""   # macOS: Homebrew formulae; Linux: x when the package manager was used

list_line() {  # status label detail size
  if [ "$1" = found ]; then printf '  %s[%s]%s %s  %s%s%s\n' "$c_green" "$(t 'found' 'var' 'есть')" "$c_off" "$2" "$c_dim" "$3" "$c_off"
  else printf '  %s[%s]%s %s - %s  %s%s%s\n' "$c_yellow" "$(t 'new' 'kur' 'новое')" "$c_off" "$2" "$3" "$c_dim" "$4" "$c_off"; fi
}

echo
echo "$(t 'ClipShift will set up:' 'ClipShift şunları kuracak:' 'ClipShift установит:')"
if [ "$PLATFORM" = macos ]; then
  if [ -z "$BREW" ]; then
    list_line new Homebrew "$(t 'macOS package manager (asks for your password)' 'macOS paket yöneticisi (yönetici parolası ister)' 'менеджер пакетов macOS (спросит пароль)')" "~300 MB"
  fi
  if [ -n "$VENV_VERSION" ]; then list_line found Python "$VENV_VERSION (ClipShift/.venv)"
  elif [ -n "$PYTHON" ]; then list_line found Python "$(py_ok "$PYTHON")"
  else
    list_line new "Python 3.12" "$(t 'runs ClipShift' 'ClipShift onunla çalışır' 'нужен для работы ClipShift')" "~70 MB"
    TO_INSTALL="$TO_INSTALL python@3.12"
  fi
  if ffmpeg_ok; then list_line found FFmpeg "$(full_ffmpeg || command -v ffmpeg)"
  else
    list_line new FFmpeg "$(t 'video and audio processing (full build with captions)' 'video ve ses işleme (altyazılı tam sürüm)' 'обработка видео и звука (полная сборка с субтитрами)')" "~300 MB"
    TO_INSTALL="$TO_INSTALL ffmpeg-full"
  fi
  if have git; then list_line found Git "$(command -v git)"
  else
    list_line new Git "$(t "downloads and updates ClipShift" 'ClipShift indirir ve günceller' 'скачает и обновляет ClipShift')" "~50 MB"
    TO_INSTALL="$TO_INSTALL git"
  fi
  if have deno || have node; then list_line found "JavaScript runtime" "$(command -v deno || command -v node)"
  else
    list_line new Deno "$(t 'needed for YouTube downloads' 'YouTube indirmeleri için gerekli' 'нужен для скачивания с YouTube')" "~40 MB"
    TO_INSTALL="$TO_INSTALL deno"
  fi
  if have ollama || [ -x /Applications/Ollama.app/Contents/Resources/ollama ]; then list_line found Ollama "$(command -v ollama || echo /Applications/Ollama.app)"
  else
    list_line new Ollama "$(t 'local AI (titles, viral score)' 'yerel yapay zekâ (başlıklar, viral puan)' 'локальный ИИ (заголовки, оценка вирусности)')" "~200 MB"
    TO_INSTALL="$TO_INSTALL ollama"
  fi
else
  if [ -n "$PKG" ]; then
    if [ "$CAN_SUDO" = 1 ]; then
      pm_note="$(t "via $PKG (asks for your password)" "$PKG ile (yönetici parolası sorulabilir)" "через $PKG (может спросить пароль)")"
    else
      pm_note="$(t "via $PKG (needs root)" "$PKG ile (root gerekli)" "через $PKG (нужны права root)")"
    fi
  else
    pm_note="$(t 'not found: install it yourself and run this script again' 'bulunamadı: elle kurup betiği yeniden çalıştırın' 'не найден: установите вручную и запустите скрипт снова')"
  fi
  if [ -n "$VENV_VERSION" ]; then list_line found Python "$VENV_VERSION (ClipShift/.venv)"
  elif [ -n "$PYTHON" ]; then list_line found Python "$(py_ok "$PYTHON")"
  else list_line new "Python 3.11-3.13" "$pm_note" "~70 MB"; fi
  if ffmpeg_ok; then list_line found FFmpeg "$(command -v ffmpeg)"
  else list_line new FFmpeg "$(t 'video and audio processing (full build with captions)' 'video ve ses işleme (altyazılı tam sürüm)' 'обработка видео и звука (полная сборка с субтитрами)')" "~80 MB"; fi
  if have git; then list_line found Git "$(command -v git)"
  else list_line new Git "$(t 'downloads and updates ClipShift' 'ClipShift indirir ve günceller' 'скачает и обновляет ClipShift')" "~20 MB"; fi
  if [ -n "$PKG" ] || ! have git || ! have ffmpeg || [ -z "$PYTHON" ]; then
    list_line new "$(t 'System packages' 'Sistem paketleri' 'Системные пакеты')" "$pm_note" "~200 MB"
    [ -n "$PKG" ] && TO_INSTALL="x"
  fi
  if have deno || have node || [ -x "$HOME/.deno/bin/deno" ]; then list_line found "JavaScript runtime" "$(command -v deno || command -v node || echo "$HOME/.deno/bin/deno")"
  else list_line new Deno "$(t 'needed for YouTube downloads' 'YouTube indirmeleri için gerekli' 'нужен для скачивания с YouTube')" "~40 MB"; fi
  if have ollama || [ -x "$HOME/.local/bin/ollama" ]; then list_line found Ollama "$(command -v ollama || echo "$HOME/.local/bin/ollama")"
  elif [ -d /run/systemd/system ]; then list_line new Ollama "$(t 'local AI (titles, viral score), optional' 'yerel yapay zekâ (başlıklar, viral puan), isteğe bağlı' 'локальный ИИ (заголовки, оценка вирусности), необязательно')" "~1 GB"; fi
fi
list_line new "$(t 'Python packages' 'Python paketleri' 'Пакеты Python')" "$(t 'inside ClipShift/.venv' 'ClipShift/.venv içine' 'внутрь ClipShift/.venv')" "~1 GB"
if [ "$NO_MODELS" = 0 ]; then
  list_line new "$(t 'AI models' 'Yapay zekâ modelleri' 'Модели ИИ')" "Whisper + Qwen 3.5" "$(t '~2-8 GB, depends on your computer' '~2-8 GB, donanıma göre' '~2–8 ГБ, зависит от компьютера')"
fi
if [ "$NO_SHORTCUTS" = 0 ]; then
  if [ "$PLATFORM" = macos ]; then
    printf '  %s[%s]%s %s\n' "$c_yellow" "$(t 'create' 'oluştur' 'создать')" "$c_off" "$(t 'ClipShift.command on the Desktop + ClipShift.app in Applications' 'Masaüstünde ClipShift.command + Uygulamalar klasöründe ClipShift.app' 'ClipShift.command на рабочем столе + ClipShift.app в Программах')"
  else
    printf '  %s[%s]%s %s\n' "$c_yellow" "$(t 'create' 'oluştur' 'создать')" "$c_off" "$(t 'ClipShift in the app menu + a shortcut on the Desktop' 'Uygulama menüsünde ClipShift + Masaüstünde kısayol' 'ClipShift в меню приложений + ярлык на рабочем столе')"
  fi
fi
if [ "$LOCAL" = 0 ]; then printf '  %s[%s]%s ClipShift -> %s\n' "$c_yellow" "$(t 'get  ' 'indir ' 'скачать')" "$c_off" "$APP_DIR"; fi

probe="$APP_DIR"
while [ ! -d "$probe" ] && [ "$probe" != "/" ] && [ "$probe" != "." ]; do probe="$(dirname "$probe")"; done
free_mb="$(df -Pk "$probe" 2>/dev/null | awk 'NR==2 {printf "%d", $4 / 1024}')"
[ -n "$free_mb" ] || free_mb="?"
echo
printf '%s%s%s\n' "$c_dim" "$(t "Space needed: up to ~12 GB. Free space: ${free_mb} GB" "Gereken yer: en fazla ~12 GB. Boş yer: ${free_mb} GB" "Нужно места: до ~12 ГБ. Свободно: ${free_mb} ГБ")" "$c_off"
if [ "$PLATFORM" = macos ] && [ "$ARCH" != "arm64" ]; then
  warn "$(t 'Intel Mac: transcription runs on the CPU (slower).' 'Intel Mac: yazıya dökme işlemcide çalışır (daha yavaş).' 'Intel Mac: расшифровка речи идёт на процессоре (медленнее).')"
fi
if [ "$PLATFORM" = linux ] && [ "$ARCH" != "x86_64" ]; then
  warn "$(t "Linux $ARCH: GPU acceleration needs an NVIDIA card; on others ClipShift uses the CPU." "Linux $ARCH: GPU hızlandırma NVIDIA kart ister; diğerlerinde ClipShift CPU kullanır." "Linux $ARCH: ускорение на видеокарте — только NVIDIA; на остальных ClipShift работает на процессоре.")"
fi
printf '%s%s%s\n\n' "$c_dim" "$(t 'Everything runs on this computer. None of your videos are uploaded anywhere.' 'Her şey bu bilgisayarda çalışır. Hiçbir videonuz internete yüklenmez.' 'Всё работает на этом компьютере. Ваши видео никуда не загружаются.')" "$c_off"

if [ "$DRY" = 1 ]; then echo "$(t 'Dry run (--dry-run): nothing was installed.' 'Deneme modu (--dry-run): hiçbir şey kurulmadı.' 'Пробный запуск (--dry-run): ничего не установлено.')"; exit 0; fi
ask "$(t 'Start the installation?' 'Kuruluma başlansın mı?' 'Начать установку?')" 1 || { echo "$(t 'Cancelled. Nothing was changed.' 'İptal edildi. Hiçbir şey değiştirilmedi.' 'Отменено. Ничего не изменено.')"; exit 0; }

TOTAL=6

# ------------------------------------------------------------------ 1. system tools
step 1 $TOTAL "$(t 'System tools' 'Sistem araçları' 'Системные программы')"
if [ "$PLATFORM" = macos ]; then
  if [ -z "$BREW" ]; then
    echo "$(t 'Installing Homebrew (it asks for your Mac password)...' 'Homebrew kuruluyor (Mac parolanız istenecek)...' 'Устанавливаем Homebrew (он спросит пароль вашего Mac)...')"
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" </dev/tty || fail "$(t 'Homebrew could not be installed: https://brew.sh' 'Homebrew kurulamadı: https://brew.sh' 'Не удалось установить Homebrew: https://brew.sh')"
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do if [ -x "$b" ]; then BREW="$b"; fi; done
    [ -n "$BREW" ] || fail "Homebrew"
    eval "$("$BREW" shellenv)"
  fi
  if [ -n "$TO_INSTALL" ]; then
    # shellcheck disable=SC2086
    "$BREW" install $TO_INSTALL || warn "$(t 'Some packages failed to install.' 'Bazı paketler kurulamadı.' 'Некоторые пакеты не установились.')"
  fi
  if [ -z "$VENV_VERSION" ]; then
    PYTHON="$(find_python || true)"
    [ -n "$PYTHON" ] || fail "$(t 'Python 3.12 was not found.' 'Python 3.12 bulunamadı.' 'Python 3.12 не найден.')"
    ok "Python $(py_ok "$PYTHON")"
  else ok "Python $VENV_VERSION"; fi
  ffmpeg_ok && ok "FFmpeg $(full_ffmpeg || command -v ffmpeg)" || warn "$(t 'FFmpeg not found (or without captions): brew install ffmpeg-full' 'FFmpeg bulunamadı (ya da altyazı desteği yok): brew install ffmpeg-full' 'FFmpeg не найден (или без поддержки субтитров): brew install ffmpeg-full')"
  have git && ok "Git $(command -v git)" || warn "$(t "Git not found: automatic updates won't work." 'Git bulunamadı: otomatik güncelleme çalışmaz.' 'Git не найден: автообновление работать не будет.')"
else
  linux_install_pkgs() {
    if [ "$CAN_SUDO" = 0 ]; then
      warn "$(t 'No sudo: install the packages yourself (see the list above), then run this script again.' 'sudo yok: paketleri elle kurun (yukarıdaki liste), sonra betiği yeniden çalıştırın.' 'Нет sudo: установите пакеты вручную (см. список выше) и запустите скрипт снова.')"
      return 1
    fi
    case "$PKG" in
      apt-get)
        $SUDO env DEBIAN_FRONTEND=noninteractive apt-get update -qq || warn "apt-get update"
        $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip ffmpeg git curl ;;
      dnf)
        $SUDO dnf install -y -q python3 python3-pip git curl ffmpeg || $SUDO dnf install -y -q python3 python3-pip git curl ffmpeg-free ;;
      pacman)
        $SUDO pacman -Sy --needed --noconfirm python python-pip ffmpeg git curl ;;
      zypper)
        $SUDO zypper --non-interactive --quiet install python3 python3-pip ffmpeg git curl ;;
      apk)
        $SUDO apk add --no-cache python3 py3-pip py3-virtualenv ffmpeg git curl ;;
      *) return 1 ;;
    esac
  }
  if [ -n "$PKG" ]; then
    echo "  $PKG ..."
    # shellcheck disable=SC2086
    linux_install_pkgs || warn "$(t 'Some system packages failed to install (see the output above).' 'Bazı sistem paketleri kurulamadı (yukarıdaki çıktıya bakın).' 'Некоторые системные пакеты не установились (см. вывод выше).')"
    # Ubuntu 22.04 and similar: the default python3 is older than 3.11. Try the newer package names too.
    if [ "$PKG" = apt-get ] && [ -z "$(find_python || true)" ] && [ "$CAN_SUDO" = 1 ]; then
      for extra in "python3.12 python3.12-venv python3.12-distutils" "python3.13 python3.13-venv"; do
        # shellcheck disable=SC2086
        $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $extra >/dev/null 2>&1 || true
        [ -n "$(find_python || true)" ] && break
      done
    fi
  fi
  PYTHON=""
  if [ -z "$VENV_VERSION" ]; then PYTHON="$(find_python || true)"; fi
  if [ -n "$VENV_VERSION" ]; then ok "Python $VENV_VERSION"
  elif [ -n "$PYTHON" ]; then ok "Python $(py_ok "$PYTHON")"
  else
    fail "$(t 'Python 3.11-3.13 was not found. Install Python 3.12 (on Ubuntu 22.04: sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt install python3.12 python3.12-venv), then run this script again.' 'Python 3.11-3.13 bulunamadı. Python 3.12 kurun, sonra betiği yeniden çalıştırın.' 'Python 3.11–3.13 не найден. Установите Python 3.12 (на Ubuntu 22.04: sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt install python3.12 python3.12-venv) и запустите скрипт снова.')"
  fi
  ffmpeg_ok && ok "FFmpeg $(command -v ffmpeg)" || warn "$(t 'FFmpeg was not found (or its build lacks captions). Install a full FFmpeg build.' 'FFmpeg bulunamadı (ya da altyazı desteği yok). Tam bir FFmpeg kurun.' 'FFmpeg не найден (или сборка без субтитров). Установите полную сборку FFmpeg.')"
  have git && ok "Git $(command -v git)" || warn "$(t "Git not found: automatic updates won't work." 'Git bulunamadı: otomatik güncelleme çalışmaz.' 'Git не найден: автообновление работать не будет.')"

  # Deno (no root): a JavaScript runtime for YouTube downloads, like on Windows and macOS.
  if ! have deno && ! have node && [ ! -x "$HOME/.deno/bin/deno" ] && have curl; then
    echo "  Deno ..."
    curl -fsSL https://deno.land/install.sh | DENO_INSTALL="$HOME/.deno" sh >/dev/null 2>&1 || true
  fi
  if [ -x "$HOME/.deno/bin/deno" ]; then export PATH="$HOME/.deno/bin:$PATH"; fi
  if have deno || have node; then ok "Deno/Node $(command -v deno || command -v node)"
  else warn "$(t 'No JavaScript runtime: YouTube downloads may not work until Deno or Node is installed.' 'JavaScript çalışma zamanı yok: Deno veya Node kurulana kadar YouTube indirmeleri çalışmayabilir.' 'Нет среды JavaScript: скачивание с YouTube может не работать, пока не установите Deno или Node.')"
  fi

  # Ollama (local AI): optional; the official script uses systemd, so only try it where systemd runs.
  if ! have ollama && [ ! -x "$HOME/.local/bin/ollama" ] && have curl && [ -d /run/systemd/system ]; then
    echo "  Ollama ..."
    curl -fsSL https://ollama.com/install.sh | sh >/dev/null 2>&1 || warn "$(t 'Ollama was not installed (optional).' 'Ollama kurulamadı (isteğe bağlı).' 'Ollama не установлен (это необязательно).')"
  fi
  if have ollama || [ -x "$HOME/.local/bin/ollama" ]; then ok "Ollama $(command -v ollama || echo "$HOME/.local/bin/ollama")"
  else warn "$(t 'Ollama is not installed: titles and scores from the local AI are off (optional).' 'Ollama kurulu değil: yerel yapay zekâ başlıkları ve puanları kapalı (isteğe bağlı).' 'Ollama не установлена: заголовки и оценки от локального ИИ отключены (это необязательно).')"
  fi
fi

# ------------------------------------------------------------------ 2. ClipShift itself
step 2 $TOTAL ClipShift
if [ "$LOCAL" = 0 ]; then
  if [ -d "$APP_DIR/.git" ]; then
    git -C "$APP_DIR" pull --ff-only --quiet || warn "$(t 'Could not pull updates.' 'Güncelleme alınamadı.' 'Не удалось обновить исходники.')"
  elif [ -d "$APP_DIR" ] && [ -n "$(ls -A "$APP_DIR" 2>/dev/null)" ]; then
    fail "$(t "The folder $APP_DIR is not empty. Pick another one: --install-dir <folder>" "$APP_DIR klasörü dolu. Başka bir klasör seçin: --install-dir <klasör>" "Папка $APP_DIR не пустая. Укажите другую: --install-dir <папка>")"
  else
    have git || fail "$(t 'Git is needed to download ClipShift.' 'Git, ClipShift indirmek için gerekli.' 'Для скачивания ClipShift нужен Git.')"
    mkdir -p "$(dirname "$APP_DIR")" 2>/dev/null || true
    git clone --quiet "$REPO_URL" "$APP_DIR" || fail "$(t 'Could not download ClipShift (git clone).' 'ClipShift indirilemedi (git clone).' 'Не удалось скачать ClipShift (git clone).')"
  fi
fi
[ -f "$APP_DIR/backend/cli.py" ] || fail "$APP_DIR: $(t 'ClipShift files not found.' 'ClipShift dosyaları bulunamadı.' 'файлы ClipShift не найдены.')"
VERSION="$(tr -d '[:space:]' < "$APP_DIR/VERSION")"  # one source of truth for the version
ok "$APP_DIR  v$VERSION"

# ------------------------------------------------------------------ 3. Python environment
step 3 $TOTAL "$(t 'Python environment (.venv)' 'Python ortamı (.venv)' 'Среда Python (.venv)')"
if [ -z "$VENV_VERSION" ]; then
  PYTHON="$(find_python || true)"
  [ -n "$PYTHON" ] || fail "$(t 'Python 3.11-3.13 was not found. Install Python 3.12, then run this script again.' 'Python 3.11-3.13 bulunamadı. Python 3.12 kurun, sonra betiği yeniden çalıştırın.' 'Python 3.11–3.13 не найден. Установите Python 3.12 и запустите скрипт снова.')"
  rm -rf "$VENV"
  "$PYTHON" -m venv "$VENV" || fail "$(t 'Could not create the Python environment. On Debian/Ubuntu install python3-venv.' 'Python ortamı oluşturulamadı. Debian/Ubuntu: python3-venv kurun.' 'Не удалось создать среду Python. На Debian/Ubuntu установите пакет python3-venv.')"
fi
ok "$VENV"

# ------------------------------------------------------------------ 4. Python packages
step 4 $TOTAL "$(t 'Python packages (this can take a few minutes)' 'Python paketleri (birkaç dakika sürebilir)' 'Пакеты Python (это может занять несколько минут)')"
"$VPY" -m pip install --upgrade --quiet --disable-pip-version-check pip
if ! "$VPY" -m pip install --upgrade --disable-pip-version-check -r "$APP_DIR/backend/requirements.txt"; then
  warn "$(t 'Trying once more...' 'Bir kez daha deneniyor...' 'Пробуем ещё раз...')"
  "$VPY" -m pip install --upgrade --disable-pip-version-check -r "$APP_DIR/backend/requirements.txt" \
    || fail "$(t 'Python packages could not be installed.' 'Python paketleri kurulamadı.' 'Не удалось установить пакеты Python.')"
fi
ok "$(t 'Packages installed' 'Paketler kuruldu' 'Пакеты установлены')"

# ------------------------------------------------------------------ 5. Checks + AI models
step 5 $TOTAL "$(t 'Checks and AI models (the first time can take a while)' 'Kontrol ve yapay zekâ modelleri (ilk seferde uzun sürebilir)' 'Проверка и модели ИИ (в первый раз может занять время)')"
if [ "$NO_MODELS" = 1 ]; then doctor_flag="--no-fix"; else doctor_flag="--download-models"; fi
"$VPY" "$APP_DIR/backend/cli.py" doctor "$doctor_flag" \
  || warn "$(t 'Some checks failed (see the table). You can run the installer again.' 'Kontrolde eksikler var (tabloya bakın). Kurulumu tekrar çalıştırabilirsiniz.' 'Не все проверки прошли (см. таблицу). Установщик можно запустить снова.')"

# ------------------------------------------------------------------ 6. Shortcuts
step 6 $TOTAL "$(t 'Shortcuts' 'Kısayollar' 'Ярлыки')"
LAUNCHER=""
apps=""
case "$PLATFORM" in
  macos) LAUNCHER="$APP_DIR/installer/macos/ClipShift.command" ;;
  *) LAUNCHER="$APP_DIR/installer/linux/ClipShift.sh" ;;
esac
if [ "$NO_SHORTCUTS" = 1 ]; then
  echo "  $(t 'Skipped.' 'Atlandı.' 'Пропущено.')"
elif [ "$PLATFORM" = macos ]; then
  chmod +x "$LAUNCHER" "$APP_DIR/installer/macos/uninstall.sh" 2>/dev/null
  desk="${SHORTCUT_DIR:-$HOME/Desktop}"
  apps="${SHORTCUT_DIR:-$HOME/Applications}"
  mkdir -p "$desk" "$apps"
  printf '#!/bin/bash\n# ClipShift: opens in your browser. Close this window to stop ClipShift.\nexec "%s"\n' "$LAUNCHER" > "$desk/ClipShift.command"
  chmod +x "$desk/ClipShift.command"
  ok "$desk/ClipShift.command"
  app="$apps/ClipShift.app"
  rm -rf "$app"
  mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
  cp "$APP_DIR/assets/icon/clipshift.icns" "$app/Contents/Resources/clipshift.icns"
  cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>ClipShift</string>
  <key>CFBundleDisplayName</key><string>ClipShift</string>
  <key>CFBundleIdentifier</key><string>io.github.alexmijack.clipshift</string>
  <key>CFBundleVersion</key><string>${VERSION}</string>
  <key>CFBundleShortVersionString</key><string>${VERSION}</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>ClipShift</string>
  <key>CFBundleIconFile</key><string>clipshift</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
</dict></plist>
PLIST
  # The app opens the launcher in Terminal (the window keeps the server running).
  printf '#!/bin/bash\nopen -a Terminal "%s"\n' "$LAUNCHER" > "$app/Contents/MacOS/ClipShift"
  chmod +x "$app/Contents/MacOS/ClipShift"
  touch "$app"
  ok "$app"
else
  chmod +x "$LAUNCHER" "$APP_DIR/installer/linux/uninstall.sh" 2>/dev/null
  if [ -n "$SHORTCUT_DIR" ]; then
    desk="$SHORTCUT_DIR"
  else
    desk="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
    [ -n "$desk" ] && [ "$desk" != "$HOME" ] || desk="$HOME/Desktop"
  fi
  apps="${SHORTCUT_DIR:-$HOME/.local/share/applications}"
  mkdir -p "$desk" "$apps"
  write_desktop() {  # write_desktop FILE [comment]
    cat > "$1" <<DESKTOP
[Desktop Entry]
Type=Application
Version=1.0
Name=ClipShift
Comment=${2:-Free, local, AI-powered Shorts clipper}
Exec="$LAUNCHER"
Icon=$APP_DIR/assets/icon/clipshift.png
Terminal=true
Categories=AudioVideo;Video;
StartupNotify=false
DESKTOP
    chmod +x "$1"
  }
  write_desktop "$desk/ClipShift.desktop"
  write_desktop "$apps/clipshift.desktop"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps" >/dev/null 2>&1 || true
  command -v gio >/dev/null 2>&1 && gio set "$desk/ClipShift.desktop" metadata::trusted true >/dev/null 2>&1 || true
  ok "$desk/ClipShift.desktop"
  ok "$apps/clipshift.desktop"
fi

if [ "$PLATFORM" = macos ]; then state_platform="macos"; else state_platform="linux"; fi
printf '{"version": "%s", "platform": "%s", "installed_tools": "%s"}\n' "$VERSION" "$state_platform" "$(echo $TO_INSTALL)" > "$APP_DIR/.install-state.json"

printf '\n%s%s%s\n' "$c_green" "$(t "ClipShift $VERSION is ready!" "ClipShift $VERSION hazır!" "ClipShift $VERSION готов!")" "$c_off"
if [ "$PLATFORM" = macos ]; then
  echo "$(t 'Double-click ClipShift.command on your Desktop or ClipShift in Applications: it opens in your browser and runs while its Terminal window is open.' 'Masaüstündeki ClipShift.command dosyasına veya Uygulamalar klasöründeki ClipShift uygulamasına çift tıklayın: tarayıcıda açılır ve Terminal penceresi açık kaldığı sürece çalışır.' 'Дважды щёлкните ClipShift.command на рабочем столе или ClipShift в Программах: он откроется в браузере и будет работать, пока открыто его окно Терминала.')"
else
  echo "$(t 'Open ClipShift from your app menu or the shortcut on your Desktop: it opens in your browser and runs while its terminal window is open.' 'ClipShift uygulamasını uygulama menüsünden veya Masaüstündeki kısayoldan açın: tarayıcıda açılır ve terminal penceresi açık kaldığı sürece çalışır.' 'Откройте ClipShift из меню приложений или с ярлыка на рабочем столе: он откроется в браузере и будет работать, пока открыто его окно терминала.')"
  echo "$(t 'Uninstall: bash' 'Kaldırma: bash' 'Удаление: bash') \"$APP_DIR/installer/linux/uninstall.sh\""
fi
if [ "$NO_LAUNCH" = 0 ] && [ "$YES" = 0 ]; then
  if ask "$(t 'Open ClipShift now?' 'ClipShift şimdi açılsın mı?' 'Открыть ClipShift сейчас?')" 1; then
    if [ "$PLATFORM" = macos ]; then
      open -a Terminal "$LAUNCHER"
    elif [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
      if have gtk-launch && gtk-launch clipshift >/dev/null 2>&1; then :
      elif have gio && gio launch "$apps/clipshift.desktop" >/dev/null 2>&1; then :
      else echo "  $(t 'Could not open it automatically: use the app menu or the desktop shortcut.' 'Otomatik açılamadı: uygulama menüsünü veya masaüstü kısayolunu kullanın.' 'Не удалось открыть автоматически: используйте меню приложений или ярлык на рабочем столе.')"; fi
    fi
  fi
fi
exit 0
