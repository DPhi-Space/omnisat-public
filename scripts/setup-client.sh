#!/usr/bin/env bash
# Bootstrap only the Python needed by the guided setup; never run as root.
set -euo pipefail
setup_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "${1:-}" == --help ]]; then
  echo 'Usage: bash scripts/setup-client.sh [--uninstall | --headless]'
  echo 'Guided macOS / Ubuntu / Debian / Arch Linux (including Omarchy) setup. Requires an interactive terminal.'
  exit 0
fi
setup_uninstall=false
setup_headless=false
if [[ "${1:-}" == --headless ]]; then setup_headless=true; shift; fi
if [[ "${1:-}" == --uninstall ]]; then setup_uninstall=true; shift; fi
if [[ $# -ne 0 ]]; then echo 'Unknown argument. Use --help.' >&2; exit 2; fi
if [[ "$EUID" -eq 0 ]]; then echo 'Run as your normal user, without sudo.' >&2; exit 1; fi
if [[ ! -t 0 ]]; then echo 'Run setup in an interactive terminal.' >&2; exit 1; fi
setup_os="$(uname -s)"
setup_arch=false
case "$setup_os" in
  Darwin) ;;
  Linux)
    # This is the operating system's own release file, not downloaded content.
    . /etc/os-release
    if [[ "${ID:-}" == arch || "${ID_LIKE:-}" =~ (^|[[:space:]])arch($|[[:space:]]) ]]; then
      setup_arch=true
    fi
    if [[ "${ID:-}" != ubuntu && "${ID:-}" != debian && "$setup_arch" != true ]]; then
      echo 'Automatic setup supports macOS, Ubuntu, Debian and Arch Linux (including Omarchy). See docs/getting-started.md.' >&2
      exit 1
    fi ;;
  *) echo 'Unsupported OS. See docs/getting-started.md for manual setup.' >&2; exit 1 ;;
esac
case "$(uname -m)" in
  x86_64|arm64|aarch64) ;;
  *) echo 'Unsupported architecture: use the manual installation guide.' >&2; exit 1 ;;
esac
setup_python=''
find_setup_python() {
  local candidate
  for candidate in "$setup_root/.venv/bin/python" python3.14 python3.13 python3.12 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3,12))' 2>/dev/null; then
      setup_python="$candidate"
      return 0
    fi
  done
  return 1
}
if ! find_setup_python; then
  if [[ "$setup_uninstall" == true ]]; then
    echo 'Uninstall requires Python 3.12+. No dependencies will be installed during removal.' >&2
    exit 1
  fi
  if [[ "$setup_os" == Darwin ]] && command -v brew >/dev/null 2>&1; then
    echo 'Python 3.12+ is needed. Install python@3.12 using your existing Homebrew? [y/N]'
    read -r setup_answer
    [[ "$setup_answer" == y || "$setup_answer" == Y ]] || exit 1
    brew install python@3.12
    setup_python="$(brew --prefix python@3.12)/bin/python3.12"
  elif [[ "$setup_os" == Linux && "$setup_arch" == true ]]; then
    echo 'Install Python with sudo pacman -Syu --needed python (includes a system upgrade)? [y/N]'
    read -r setup_answer
    [[ "$setup_answer" == y || "$setup_answer" == Y ]] || exit 1
    sudo pacman -Syu --needed python
    find_setup_python || { echo 'Python 3.12+ is required.' >&2; exit 1; }
  elif [[ "$setup_os" == Linux ]]; then
    echo 'Python 3.12+ is needed. Install distribution Python and venv packages using sudo apt-get? [y/N]'
    read -r setup_answer
    [[ "$setup_answer" == y || "$setup_answer" == Y ]] || exit 1
    sudo apt-get update
    sudo apt-get install python3 python3-venv
    if ! find_setup_python; then
  if [[ "$setup_uninstall" == true ]]; then
    echo 'Uninstall requires Python 3.12+. No dependencies will be installed during removal.' >&2
    exit 1
  fi
      echo 'Your distribution supplies Python older than 3.12. Install Python 3.12+ with venv support, then rerun setup.' >&2
      exit 1
    fi
  else
    echo 'Install Python 3.12+ from https://www.python.org/downloads/macos/ and rerun this command.'
    open 'https://www.python.org/downloads/macos/' || true
    exit 1
  fi
fi
if [[ "$setup_uninstall" == true ]]; then
  exec "$setup_python" "$setup_root/scripts/setup_client.py" --uninstall
fi
if [[ "$setup_headless" == true ]]; then
  exec "$setup_python" "$setup_root/scripts/setup_client.py" --headless
fi
exec "$setup_python" "$setup_root/scripts/setup_client.py"
