#!/usr/bin/env python3
"""Einstiegspunkt für das Statusleisten-Symbol (siehe cmm/tray.py)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cmm.tray import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
