#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Cross-platform dependency installer for JBD BMS CLI Tool."""
import os
import subprocess
import sys


def main() -> None:
    root = os.path.dirname(os.path.abspath(__file__))
    req_file = os.path.join(root, "requirements.txt")
    if not os.path.exists(req_file):
        print(f"Error: {req_file} not found.")
        sys.exit(1)

    print(f"Installing dependencies from {req_file} using {sys.executable}...")
    cmd = [sys.executable, "-m", "pip", "install", "-r", req_file]
    subprocess.check_call(cmd)
    print("All dependencies installed successfully.")


if __name__ == "__main__":
    main()
