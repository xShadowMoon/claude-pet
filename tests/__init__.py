# -*- coding: utf-8 -*-
"""Test package bootstrap for src/ layout and packaging/ modules."""

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _rel in ("src", "packaging"):
    _path = os.path.join(_ROOT, _rel)
    if _path not in sys.path:
        sys.path.insert(0, _path)
