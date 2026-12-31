"""Causes entry point.

    uv run main.py [project.causes]   # the app (milestone 2 harness for now)
    uv run python -m causes.demo      # the milestone 1 layout demo
"""

import sys

from causes.app import main

if __name__ == "__main__":
    sys.exit(main())
