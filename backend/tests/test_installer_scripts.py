"""Static checks of the macOS / Linux shell scripts (they can't run on the Windows / Linux CI)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = [ROOT / "install.sh", ROOT / "installer" / "macos" / "uninstall.sh",
           ROOT / "installer" / "macos" / "ClipShift.command",
           ROOT / "installer" / "linux" / "uninstall.sh", ROOT / "installer" / "linux" / "ClipShift.sh"]
# Environment variables that may be unset on a normal Mac / Linux desktop.
OPTIONAL_ENV = ("SHARKYCLIPS_HOME", "HF_HOME", "LANG")


def test_optional_env_vars_have_defaults_under_set_u():
    """`set -u` aborts the script on an unset variable: optional ones need ${VAR:-...}."""
    for script in SCRIPTS:
        text = script.read_text(encoding="utf-8")
        if "set -u" not in text:
            continue
        for var in OPTIONAL_ENV:
            bare = re.findall(rf"\$(?:{var}\b|\{{{var}\}})", text)
            assert not bare, f"{script.name}: ${var} without a default under set -u"


def test_launcher_matches_the_uninstallers_process_pattern():
    """The uninstaller stops ClipShift with `pkill -f "$APP_DIR/.venv/bin/python"`, so the
    launcher must start Python by its absolute path."""
    launcher = (ROOT / "installer" / "macos" / "ClipShift.command").read_text(encoding="utf-8")
    uninstall = (ROOT / "installer" / "macos" / "uninstall.sh").read_text(encoding="utf-8")
    assert 'pkill -f "$APP_DIR/.venv/bin/python"' in uninstall
    assert '"$APP_DIR/.venv/bin/python" "$APP_DIR/backend/cli.py" launch' in launcher


def test_launcher_finds_homebrew_tools():
    launcher = (ROOT / "installer" / "macos" / "ClipShift.command").read_text(encoding="utf-8")
    assert "/opt/homebrew/bin/brew" in launcher and "shellenv" in launcher


def test_linux_launcher_matches_the_uninstallers_process_pattern():
    """Same contract as on macOS: the absolute Python path starts the app and stops it."""
    launcher = (ROOT / "installer" / "linux" / "ClipShift.sh").read_text(encoding="utf-8")
    uninstall = (ROOT / "installer" / "linux" / "uninstall.sh").read_text(encoding="utf-8")
    assert 'pkill -f "$APP_DIR/.venv/bin/python"' in uninstall
    assert '"$APP_DIR/.venv/bin/python" "$APP_DIR/backend/cli.py" launch' in launcher
    # deno / ollama installed for the user land in ~/.deno/bin and ~/.local/bin
    assert "$HOME/.deno/bin" in launcher and "$HOME/.local/bin" in launcher


def test_install_sh_handles_macos_and_linux():
    """One install.sh for macOS (Homebrew) and Linux (apt / dnf / pacman / zypper / apk)."""
    text = (ROOT / "install.sh").read_text(encoding="utf-8")
    assert 'REPO_URL="https://github.com/alexmijack/clipshift.git"' in text
    assert "utkualsir" not in text
    assert "Darwin) PLATFORM=macos" in text and "Linux) PLATFORM=linux" in text
    assert 'if [ "$PLATFORM" = macos ]' in text and "Homebrew/install" in text
    for pm in ("apt-get", "dnf", "pacman", "zypper", "apk"):
        assert pm in text, f"install.sh never tries {pm}"
    # Linux launchers: an app-menu entry and a desktop shortcut to the Linux launcher
    assert "installer/linux/ClipShift.sh" in text
    assert '"$desk/ClipShift.desktop"' in text and '"$apps/clipshift.desktop"' in text
    assert "$HOME/.local/share/applications" in text
    assert "Icon=$APP_DIR/assets/icon/clipshift.png" in text and "Terminal=true" in text
    # the same three languages as the uninstallers: English, Turkish, Russian
    for lang in ('LANG_CHOICE="tr"', 'LANG_CHOICE="ru"'):
        assert lang in text


def test_uninstallers_speak_english_turkish_russian():
    for name in ("macos", "linux"):
        text = (ROOT / "installer" / name / "uninstall.sh").read_text(encoding="utf-8")
        assert "[--lang en|tr|ru]" in text
        assert 'LANG_CHOICE="tr"' in text and 'LANG_CHOICE="ru"' in text


def test_every_release_gets_install_sh():
    """Issue #20: the README tells Mac users to download install.sh from the latest release, so
    the tag workflow must attach it, in a job that doesn't wait for the Windows installer."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "**`install.sh`** from the [latest release]" in readme
    flow = (ROOT / ".github" / "workflows" / "installer.yml").read_text(encoding="utf-8")
    assert re.search(r'push:\s*\n\s*tags: \["v\*"\]', flow)
    # the jobs are the 2-space-indented keys under `jobs:`
    jobs = dict(re.findall(r"(?m)^  ([\w-]+):\n((?:(?:    .*)?\n)+)", flow.split("\njobs:\n", 1)[1]))
    job = jobs["macos-script"]
    # 1.2.80: it waits only for the golden path (no release while the core flow is broken), never
    # for the Windows installer build
    needs = re.search(r"needs: \[([^\]]*)\]", job)
    assert needs is None or needs.group(1).strip() == "golden-path", needs
    assert "build-test-release" not in job and "contents: write" in job
    gate = jobs["build-test-release"]
    assert re.search(r"needs: \[golden-path\]", gate), "the installer must wait for the golden path"
    assert 'gh release upload "v$v" install.sh install.sh.sha256' in job


def test_scripts_use_lf_line_endings():
    for script in SCRIPTS:
        assert b"\r\n" not in script.read_bytes(), f"{script.name} has CRLF line endings (breaks bash)"
