#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/manors/JBD-BMS"
TAR_URL="${REPO_URL}/archive/refs/heads/main.tar.gz"
INSTALL_DIR="${JBD_BMS_DIR:-$HOME/jbd-bms}"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is required but not found." >&2
    exit 1
fi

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
python3 "${INSTALL_DIR}/install_deps.py"

PY_BIN="python3"
if [ -x "${INSTALL_DIR}/.venv/bin/python" ]; then
    PY_BIN="${INSTALL_DIR}/.venv/bin/python"
fi

BIN_DIR="/usr/local/bin"
if [ ! -w "${BIN_DIR}" ]; then
    BIN_DIR="$HOME/.local/bin"
    mkdir -p "${BIN_DIR}"
fi

cat > "${BIN_DIR}/jbd-bms" <<EOF
#!/usr/bin/env bash
exec "${PY_BIN}" "${INSTALL_DIR}/jbd_bms.py" "\$@"
EOF
chmod +x "${BIN_DIR}/jbd-bms"

echo ""
echo "Installed successfully!"
echo "  Directory : ${INSTALL_DIR}"
echo "  Command   : ${BIN_DIR}/jbd-bms (or: python3 ${INSTALL_DIR}/jbd_bms.py)"
echo "  Try now   : python3 ${INSTALL_DIR}/jbd_bms.py"
