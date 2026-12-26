#!/usr/bin/env python
"""Django's command-line utility for the pokeml website API.

    uv run --extra cpu --extra web python web/api/manage.py runserver 8001
"""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]  # this folder, then the repo root (for pokeml)


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
