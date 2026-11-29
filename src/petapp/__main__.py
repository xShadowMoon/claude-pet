# -*- coding: utf-8 -*-
"""Allow launching the desktop pet via `python -m petapp`."""

import sys

from .main import main

if __name__ == "__main__":
    sys.exit(main())
