#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/manors/JBD-BMS"
TAR_URL="${REPO_URL}/archive/refs/heads/main.tar.gz"
INSTALL_DIR="${JBD_BMS_DIR:-$HOME/jbd_bms}"

SUDO=""
if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
fi

ensure_python_env() {
    local need_py=0 need_pip=0 need_venv=0
    if ! command -v python3 >/dev/null 2>&1; then
        need_py=1 need_pip=1 need_venv=1
    else
        python3 -m pip --version >/dev/null 2>&1 || need_pip=1
        python3 -c "import ensurepip, venv" >/dev/null 2>&1 || need_venv=1
    fi

    if [ "$need_py" -eq 0 ] && [ "$need_pip" -eq 0 ] && [ "$need_venv" -eq 0 ]; then
        return 0
    fi

    echo "==> Detecting/installing missing Python environment (python3/pip/venv)..."
    if command -v apt-get >/dev/null 2>&1; then
        $SUDO apt-get update -qq
        $SUDO apt-get install -y python3 python3-pip python3-venv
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

if command -v git >/dev/null 2>&1; then
    if [ -d "${INSTALL_DIR}/.git" ]; then
        git -C "${INSTALL_DIR}" pull --ff-only
    else
        rm -rf "${INSTALL_DIR}"
        git clone --depth 1 "${REPO_URL}.git" "${INSTALL_DIR}"
    fi
else
    TMP_DIR="$(mktemp -d)"
    trap 'rm -rf "$TMP_DIR"' EXIT
    curl -fsSL "${TAR_URL}" | tar -xz -C "${TMP_DIR}"
    rm -rf "${INSTALL_DIR}"
    mv "${TMP_DIR}/JBD-BMS-main" "${INSTALL_DIR}"
fi

echo "==> Installing Python dependencies..."
python3 "${INSTALL_DIR}/cli/install_deps.py"

PY_BIN="python3"
if [ -x "${INSTALL_DIR}/.venv/bin/python" ]; then
    PY_BIN="${INSTALL_DIR}/.venv/bin/python"
fi

BIN_DIR="/usr/local/bin"
if [ ! -w "${BIN_DIR}" ]; then
    BIN_DIR="$HOME/.local/bin"
    mkdir -p "${BIN_DIR}"
fi

cat > "${BIN_DIR}/jbd-cli" <<EOF
#!/usr/bin/env bash
exec "${PY_BIN}" "${INSTALL_DIR}/cli/jbd-cli" "\$@"
EOF
chmod +x "${BIN_DIR}/jbd-cli"

echo ""
echo "Installed successfully!"
echo "  Directory : ${INSTALL_DIR}"
echo "  Command   : ${BIN_DIR}/jbd-cli (or: ${PY_BIN} ${INSTALL_DIR}/cli/jbd-cli)"
echo "  Try now   : jbd-cli"
