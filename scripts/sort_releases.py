#!/usr/bin/env python3
"""Compatibility entry point for repairing GitHub Releases ordering."""

import os
import sys
from pathlib import Path


if __name__ == "__main__":
    mirror = Path(__file__).with_name("mirror.py")
    os.execv(sys.executable, [sys.executable, "-I", "-B", str(mirror), "--repair-order", *sys.argv[1:]])
