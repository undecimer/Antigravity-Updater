#!/usr/bin/env bash
# Zero-sudo cross-distro installer for antigravity-updater.
# Works both from a local git checkout (`./install.sh`) and via curl-pipe-bash.
set -euo pipefail

REPO_URL="${ANTIGRAVITY_UPDATER_REPO:-https://github.com/undecimer/Antigravity-Updater.git}"
DATA_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}"
INSTALL_DIR="${DATA_HOME}/antigravity-updater"
BIN_DIR="${ANTIGRAVITY_BIN_DIR:-${HOME}/.local/bin}"
WRAPPER="${BIN_DIR}/antigravity-updater"

ENABLE_TIMER=1
TIMER_MODE="notify"
TIMER_INTERVAL="daily"
INSTALL_TARGET=""

usage() {
    cat <<'EOF'
Usage: install.sh [OPTIONS]

Options:
  --install <app|ide|cli|all> Immediately install Antigravity App, IDE, and/or CLI after setup
  --timer-mode <notify|auto> Background timer mode (default: notify)
  --interval <daily|weekly>  Timer interval (default: daily)
  --no-timer                Do not enable the background update timer
  -h, --help                Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --install)    INSTALL_TARGET="${2:-}"; shift 2 ;;
        --timer-mode) TIMER_MODE="${2:-notify}"; shift 2 ;;
        --interval)   TIMER_INTERVAL="${2:-daily}"; shift 2 ;;
        --no-timer)   ENABLE_TIMER=0; shift ;;
        -h|--help)    usage; exit 0 ;;
        *)            echo "Unknown option: $1" >&2; usage; exit 2 ;;
    esac
done

if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR: python3 (>= 3.9) is required." >&2
    exit 1
fi

python3 -c 'import sys; assert sys.version_info >= (3, 9)' 2>/dev/null || {
    echo "ERROR: Python 3.9 or newer is required (found $(python3 --version))." >&2
    exit 1
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
mkdir -p "${INSTALL_DIR}" "${BIN_DIR}"

if [[ -n "${SCRIPT_DIR}" && -d "${SCRIPT_DIR}/src/antigravity_updater" ]]; then
    echo "==> Installing antigravity-updater from local repository (${SCRIPT_DIR})..."
    rm -rf "${INSTALL_DIR}/src"
    cp -r "${SCRIPT_DIR}/src" "${INSTALL_DIR}/src"
else
    if ! command -v git >/dev/null 2>&1; then
        echo "ERROR: git is required for remote installation." >&2
        exit 1
    fi
    TMP_CLONE="$(mktemp -d)"
    trap 'rm -rf "${TMP_CLONE}"' EXIT
    echo "==> Cloning ${REPO_URL}..."
    git clone --depth 1 "${REPO_URL}" "${TMP_CLONE}"
    rm -rf "${INSTALL_DIR}/src"
    cp -r "${TMP_CLONE}/src" "${INSTALL_DIR}/src"
fi

cat > "${WRAPPER}" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${INSTALL_DIR}/src\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m antigravity_updater "\$@"
EOF
chmod 755 "${WRAPPER}"

echo "==> Installed CLI wrapper at ${WRAPPER}"
"${WRAPPER}" --version

if [[ -n "${INSTALL_TARGET}" ]]; then
    echo "==> Installing Antigravity (${INSTALL_TARGET})..."
    "${WRAPPER}" install "${INSTALL_TARGET}"
fi

if [[ "${ENABLE_TIMER}" -eq 1 ]]; then
    echo "==> Enabling ${TIMER_INTERVAL} background update timer (mode: ${TIMER_MODE})..."
    "${WRAPPER}" timer enable --interval "${TIMER_INTERVAL}" --mode "${TIMER_MODE}" || \
        echo "Warning: Could not enable background timer automatically; run 'antigravity-updater timer enable' later." >&2
fi

case ":${PATH}:" in
    *":${BIN_DIR}:"*) ;;
    *)
        echo
        echo "NOTE: ${BIN_DIR} is not currently in your \$PATH."
        echo "Add this line to your ~/.bashrc or ~/.zshrc:"
        echo "  export PATH=\"${BIN_DIR}:\$PATH\""
        ;;
esac

echo
echo "Done! Try:"
echo "  antigravity-updater status"
echo "  antigravity-updater doctor"
echo "  antigravity-updater install all"
echo "  antigravity-updater install cli"
