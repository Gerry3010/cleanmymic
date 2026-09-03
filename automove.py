#!/usr/bin/env python3
"""Einstiegspunkt des Auto-Umschalt-Dienstes (siehe cmm/automove.py)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cmm.automove import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
