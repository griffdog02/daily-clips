"""Bring the database up to this version's schema (safe if it's already newer).

    python -m app.jobs.migrate
"""

from __future__ import annotations

import logging
import sys

from app.db import database_revision, run_migrations


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    run_migrations()
    print(f"Database ready (schema revision {database_revision()}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
