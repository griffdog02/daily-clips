"""Archive the database and start fresh (for demos).

    python -m app.jobs.reset_data --lookback 48 --yes
"""

from __future__ import annotations

import argparse
import sys

from app.db import run_migrations, session_factory
from app.services.reset import LOOKBACK_CHOICES, ResetRefused, archive_and_reset, data_counts
from app.settings import get_config


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.jobs.reset_data", description=__doc__)
    ap.add_argument("--lookback", type=int, default=48, choices=LOOKBACK_CHOICES,
                    help="Hours the next collection looks back (default 48)")
    ap.add_argument("--yes", action="store_true", help="Don't ask for confirmation")
    args = ap.parse_args(argv)
    cfg = get_config()
    run_migrations()
    with session_factory()() as session:
        editions, articles = data_counts(session)
        if not args.yes:
            answer = input(f"Archive and clear {editions} edition(s) / {articles} article(s)? Type RESET: ")
            if answer.strip() != "RESET":
                print("Cancelled.")
                return 1
        try:
            r = archive_and_reset(session, cfg, args.lookback)
        except ResetRefused as exc:
            print(f"Not reset: {exc}", file=sys.stderr)
            return 2
    print(f"Archived {r.editions} edition(s) / {r.articles} article(s) to {r.archive_path}")
    print(f"Data cleared. The next collection will look back {r.lookback_hours} hours.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
