#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/manors/JBD-BMS"
TAR_URL="${REPO_URL}/archive/refs/heads/main.tar.gz"
INSTALL_DIR="${JBD_BMS_DIR:-/opt/jbd_bms}"
NO_VENV="${NO_VENV:-0}"

for arg in "$@"; do
    case "$arg" in
        --no-venv) NO_VENV=1 ;;
    esac
done

SUDO=""
if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
fi

ensure_python_env() {
    local need_py=0 need_pip=0 need_venv=0
    if ! command -v python3 >/dev/null 2>&1; then
        need_py=1 need_pip=1
        [ "$NO_VENV" -eq 0 ] && need_venv=1
    else
        python3 -m pip --version >/dev/null 2>&1 || need_pip=1
        if [ "$NO_VENV" -eq 0 ]; then
            python3 -c "import ensurepip, venv" >/dev/null 2>&1 || need_venv=1
        fi
    fi

    if [ "$need_py" -eq 0 ] && [ "$need_pip" -eq 0 ] && [ "$need_venv" -eq 0 ]; then
        return 0
    fi

    echo "==> Detecting/installing missing Python environment..."
    if command -v apt-get >/dev/null 2>&1; then
        local pkgs="python3 python3-pip"
        [ "$NO_VENV" -eq 0 ] && pkgs="${pkgs} python3-venv"
        $SUDO apt-get update -qq
        # shellcheck disable=SC2086
        $SUDO apt-get install -y $pkgs
    elif command -v dnf >/dev/null 2>&1; then
        $SUDO dnf install -y python3 python3-pip
    elif command -v yum >/dev/null 2>&1; then
        $SUDO yum install -y python3 python3-pip
    elif command -v pacman >/dev/null 2>&1; then
        $SUDO pacman -Sy --noconfirm python python-pip
    elif command -v apk >/dev/null 2>&1; then
        $SUDO apk add --no-cache python3 py3-pip
    elif command -v zypper >/dev/null 2>&1; then
        $SUDO zypper install -y python3 python3-pip
    elif command -v brew >/dev/null 2>&1; then
        brew install python3
    elif [ "$need_py" -eq 1 ]; then
        echo "Error: python3 not found and no supported package manager detected." >&2
        exit 1
    fi
}

ensure_python_env

echo "==> Installing JBD-BMS into ${INSTALL_DIR}..."
$SUDO mkdir -p "$(dirname "${INSTALL_DIR}")"

if command -v git >/dev/null 2>&1; then
    if [ -d "${INSTALL_DIR}/.git" ]; then
        $SUDO git -C "${INSTALL_DIR}" pull --ff-only
    else
        $SUDO rm -rf "${INSTALL_DIR}"
        $SUDO git clone --depth 1 "${REPO_URL}.git" "${INSTALL_DIR}"
    fi
else
    TMP_DIR="$(mktemp -d)"
    trap 'rm -rf "$TMP_DIR"' EXIT
    curl -fsSL "${TAR_URL}" | tar -xz -C "${TMP_DIR}"
    $SUDO rm -rf "${INSTALL_DIR}"
    $SUDO mv "${TMP_DIR}/JBD-BMS-main" "${INSTALL_DIR}"
fi

echo "==> Installing Python dependencies..."
if [ "$NO_VENV" -eq 1 ]; then
    $SUDO python3 "${INSTALL_DIR}/cli/install_deps.py" --no-venv
else
    $SUDO python3 "${INSTALL_DIR}/cli/install_deps.py"
fi

PY_BIN="python3"
if [ "$NO_VENV" -eq 0 ] && [ -x "${INSTALL_DIR}/.venv/bin/python" ]; then
    PY_BIN="${INSTALL_DIR}/.venv/bin/python"
fi

BIN_DIR="/usr/local/bin"
if [ ! -w "${BIN_DIR}" ] && [ -z "${SUDO}" ]; then
    BIN_DIR="$HOME/.local/bin"
    mkdir -p "${BIN_DIR}"
fi

$SUDO tee "${BIN_DIR}/jbd-cli" >/dev/null <<EOF
#!/usr/bin/env bash
exec "${PY_BIN}" "${INSTALL_DIR}/cli/jbd-cli" "\$@"
EOF
$SUDO chmod +x "${BIN_DIR}/jbd-cli"

echo ""
echo "Installed successfully!"
echo "  Directory : ${INSTALL_DIR}"
echo "  Command   : ${BIN_DIR}/jbd-cli (or: ${PY_BIN} ${INSTALL_DIR}/cli/jbd-cli)"
echo "  Mode      : $([ "$NO_VENV" -eq 1 ] && echo 'system (no venv)' || echo 'venv')"
echo "  Try now   : jbd-cli"
