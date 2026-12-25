#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cross-platform dependency installer for JBD BMS CLI Tool (with PEP 668 support)."""
import os
import subprocess
import sys
from typing import List, Optional


def _venv_python(venv_dir: str) -> str:
    if os.name == "nt":
        return os.path.join(venv_dir, "Scripts", "python.exe")
    return os.path.join(venv_dir, "bin", "python")


def _run_pip(py_exe: str, req_file: str, extra_args: Optional[List[str]] = None) -> subprocess.CompletedProcess:
    cmd = [py_exe, "-m", "pip", "install", *(extra_args or []), "-r", req_file]
    return subprocess.run(cmd, text=True, capture_output=True)


def main() -> None:
    root = os.path.dirname(os.path.abspath(__file__))
    req_file = os.path.join(root, "requirements.txt")
    if not os.path.exists(req_file):
        print(f"Error: {req_file} not found.")
        sys.exit(1)

    print(f"Installing dependencies from {req_file} using {sys.executable}...")
    res = _run_pip(sys.executable, req_file)
    if res.returncode == 0:
        if res.stdout:
            print(res.stdout, end="")
        print("All dependencies installed successfully.")
        return

    err_text = (res.stderr or "") + (res.stdout or "")
    if "externally-managed-environment" not in err_text:
        print(err_text, file=sys.stderr, end="")
        sys.exit(res.returncode)

    # PEP 668 (Debian/Ubuntu/Armbian): create local .venv first
    venv_dir = os.path.join(root, ".venv")
    venv_py = _venv_python(venv_dir)
    print("Detected PEP 668 externally-managed Python environment; trying local .venv...")
    venv_res = subprocess.run([sys.executable, "-m", "venv", venv_dir], text=True, capture_output=True)
    if venv_res.returncode == 0 and os.path.exists(venv_py):
        res2 = _run_pip(venv_py, req_file)
        if res2.returncode == 0:
            if res2.stdout:
                print(res2.stdout, end="")
            print(f"All dependencies installed into {venv_dir}.")
            return
        print((res2.stderr or "") + (res2.stdout or ""), file=sys.stderr, end="")
    else:
        print(
            f"Warning: could not create .venv ({(venv_res.stderr or venv_res.stdout).strip()}); "
            "falling back to --break-system-packages...",
            file=sys.stderr,
        )

    res3 = _run_pip(sys.executable, req_file, ["--break-system-packages"])
    if res3.returncode == 0:
        if res3.stdout:
            print(res3.stdout, end="")
        print("All dependencies installed successfully (with --break-system-packages).")
        return

    print((res3.stderr or "") + (res3.stdout or ""), file=sys.stderr, end="")
    sys.exit(res3.returncode)


if __name__ == "__main__":
    main()
