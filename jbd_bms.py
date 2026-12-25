#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
_VENV_PY = os.path.join(
    _ROOT, ".venv", "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python"
)
if sys.prefix == sys.base_prefix and os.path.exists(_VENV_PY):
    os.execv(_VENV_PY, [_VENV_PY, os.path.abspath(__file__), *sys.argv[1:]])

from jbd_bms.cli import main

if __name__ == "__main__":
    main()
