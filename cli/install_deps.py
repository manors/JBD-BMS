#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cross-platform dependency installer for JBD BMS CLI Tool (auto-bootstraps pip/venv & PEP 668)."""
import os
import shutil
import subprocess
import sys
from typing import List, Optional


def _venv_python(venv_dir: str) -> str:
    if os.name == "nt":
        return os.path.join(venv_dir, "Scripts", "python.exe")
    return os.path.join(venv_dir, "bin", "python")


def _pkg_prefix() -> List[str]:
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("sudo"):
        return ["sudo"]
    return []


def _install_system_python_tools(need_venv: bool = False) -> bool:
    """Install python3-pip / python3-venv via OS package manager if available."""
    prefix = _pkg_prefix()
    if shutil.which("apt-get"):
        pkgs = ["python3-pip", "python3-venv"] if need_venv else ["python3-pip"]
        print(f"Installing system packages ({' '.join(pkgs)}) via apt-get...")
        subprocess.run([*prefix, "apt-get", "update", "-qq"], check=False)
        return subprocess.run([*prefix, "apt-get", "install", "-y", *pkgs]).returncode == 0
    for mgr, cmd in [
        ("dnf", ["dnf", "install", "-y", "python3-pip"]),
        ("yum", ["yum", "install", "-y", "python3-pip"]),
        ("pacman", ["pacman", "-Sy", "--noconfirm", "python-pip"]),
        ("apk", ["apk", "add", "--no-cache", "py3-pip"]),
        ("zypper", ["zypper", "install", "-y", "python3-pip"]),
    ]:
        if shutil.which(mgr):
            print(f"Installing system pip via {mgr}...")
            return subprocess.run([*prefix, *cmd]).returncode == 0
    return False


def _ensure_pip() -> None:
    if subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True).returncode == 0:
        return
    print("pip not found; bootstrapping pip...")
    if subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], capture_output=True).returncode == 0:
        return
    if _install_system_python_tools(need_venv=True):
        if subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True).returncode == 0:
            return
    print("Error: pip is not available and could not be installed automatically.", file=sys.stderr)
    sys.exit(1)


def _run_pip(py_exe: str, req_file: str, extra_args: Optional[List[str]] = None) -> subprocess.CompletedProcess:
    cmd = [py_exe, "-m", "pip", "install", *(extra_args or []), "-r", req_file]
    return subprocess.run(cmd, text=True, capture_output=True)


def _create_venv(venv_dir: str) -> subprocess.CompletedProcess:
    res = subprocess.run([sys.executable, "-m", "venv", venv_dir], text=True, capture_output=True)
    if res.returncode != 0 and _install_system_python_tools(need_venv=True):
        shutil.rmtree(venv_dir, ignore_errors=True)
        res = subprocess.run([sys.executable, "-m", "venv", venv_dir], text=True, capture_output=True)
    return res


def _try_apt_python_deps() -> bool:
    """Try installing prebuilt bleak/pyserial via apt-get (lightweight, no venv)."""
    if not shutil.which("apt-get"):
        return False
    prefix = _pkg_prefix()
    print("Trying lightweight system packages (python3-bleak python3-serial) via apt-get...")
    subprocess.run([*prefix, "apt-get", "update", "-qq"], check=False)
    if subprocess.run([*prefix, "apt-get", "install", "-y", "python3-bleak", "python3-serial"]).returncode != 0:
        return False
    return subprocess.run([sys.executable, "-c", "import bleak, serial"], capture_output=True).returncode == 0


def main() -> None:
    no_venv = "--no-venv" in sys.argv[1:] or os.environ.get("NO_VENV") == "1"
    cli_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(cli_dir)
    req_file = os.path.join(cli_dir, "requirements.txt")
    if not os.path.exists(req_file):
        print(f"Error: {req_file} not found.")
        sys.exit(1)

    if no_venv:
        if _try_apt_python_deps():
            print("All dependencies installed via apt-get (no venv).")
            return
        _ensure_pip()
        print(f"Installing dependencies without venv using {sys.executable}...")
        res = _run_pip(sys.executable, req_file)
        if res.returncode == 0:
            if res.stdout:
                print(res.stdout, end="")
            print("All dependencies installed successfully (no venv).")
            return
        err_text = (res.stderr or "") + (res.stdout or "")
        if "externally-managed-environment" in err_text:
            res_bsp = _run_pip(sys.executable, req_file, ["--break-system-packages"])
            if res_bsp.returncode == 0:
                if res_bsp.stdout:
                    print(res_bsp.stdout, end="")
                print("All dependencies installed successfully (no venv, --break-system-packages).")
                return
            print((res_bsp.stderr or "") + (res_bsp.stdout or ""), file=sys.stderr, end="")
            sys.exit(res_bsp.returncode)
        print(err_text, file=sys.stderr, end="")
        sys.exit(res.returncode)

    _ensure_pip()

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

    # PEP 668 (Debian/Ubuntu/Armbian): create local .venv at repo root (auto-installing python3-venv if missing)
    venv_dir = os.path.join(repo_root, ".venv")
    venv_py = _venv_python(venv_dir)
    print("Detected PEP 668 externally-managed Python environment; setting up local .venv...")
    venv_res = _create_venv(venv_dir)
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
