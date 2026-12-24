"""Command-line entry point for an edition run.

    python -m app.jobs.run_edition --fixture --date 2026-12-01            # import fixture feed
    python -m app.jobs.run_edition --demo --date 2026-12-01               # fixture import, include all, export
    python -m app.jobs.run_edition --date 2026-12-01 --export             # write the handoff JSON

    python -m app.jobs.run_edition --live                                 # real sources, today
    python -m app.jobs.run_edition --live --feed-url https://rss.app/feeds/XXXX.xml   # RSS.app-style feed
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from app.db import run_migrations, session_factory
from app.services.ai.manual import build_fixture_response, import_response
from app.services.documents import generate_outputs
from app.services.editions import collect_from_fixture, get_edition_by_date, include_remaining
from app.services.handoff import export_handoff
from app.settings import REPO_ROOT, get_config


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.jobs.run_edition", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", type=date.fromisoformat, help="Edition date YYYY-MM-DD (default: today, local tz)")
    ap.add_argument("--fixture", action="store_true", help="Collect from the local fixture feed")
    ap.add_argument("--feed", type=Path, help="Alternate fixture RSS file")
    ap.add_argument("--live", action="store_true", help="Live collection from the configured sources")
    ap.add_argument("--scheduled", action="store_true", help="Scheduled live run (same as --live)")
    ap.add_argument("--feed-url", help="Ingest this RSS URL instead of building the custom bundle (RSS.app mode)")
    ap.add_argument("--resume", action="store_true", help="Resume an existing edition (runs are idempotent)")
    ap.add_argument("--ai-response", type=Path, help="Validate and import an AI JSON response file")
    ap.add_argument("--generate", action="store_true", help="Generate DOCX/HTML/TXT/report")
    ap.add_argument("--export", action="store_true", help="Write Daily Clips Handoff - YYYY-MM-DD.json")
    ap.add_argument("--demo", action="store_true", help="--fixture + include all + --export")
    args = ap.parse_args(argv)

    cfg = get_config()
    run_date = args.date or datetime.now(cfg.tz).date()
    if args.feed_url:
        cfg.file.rss.mode = "rss_app"
        cfg.file.rss.bundle_url = args.feed_url

    run_migrations()
    with session_factory()() as session:
        if args.live or args.scheduled or args.feed_url:
            from app.services.collection import collect_live

            result = collect_live(session, cfg, run_date)
            e = result.edition
            print(f"Edition {e.run_date} (id {e.id}) [{cfg.rss.mode}]: {result.new_articles} new, "
                  f"{e.included_count} to review, {e.excluded_count} filtered, status {e.status}")
            for c in e.source_checks:
                print(f"  {c.source.name:28} {c.status:8} seen={c.items_seen:<4} matched={c.items_matched:<3} "
                      f"new={c.items_in_window:<3} {(c.detail or '')[:90]}")
            for err in result.errors:
                print(f"  ! {err}", file=sys.stderr)
            if e.status == "failed":
                return 1
        if args.fixture or args.demo:
            result = collect_from_fixture(session, cfg, run_date, feed_path=args.feed)
            e = result.edition
            print(f"Edition {e.run_date} (id {e.id}): {result.new_articles} new, "
                  f"{result.already_present} already present -> {e.included_count} included, "
                  f"{e.excluded_count} excluded, {e.warning_count} warning(s), status {e.status}")
            for err in result.errors:
                print(f"  ! {err}", file=sys.stderr)
            if e.status == "failed":
                return 1

        edition = get_edition_by_date(session, run_date)
        if edition is None:
            print(f"ERROR: no edition for {run_date}. Run with --fixture first.", file=sys.stderr)
            return 1

        raw = None
        if args.ai_response:
            raw = args.ai_response.read_text(encoding="utf-8-sig")
        if raw is not None:
            res = import_response(session, cfg, edition, raw)
            if not res.ok:
                print("AI response rejected:", file=sys.stderr)
                for i in res.issues:
                    print(f"  - {i.scope}: {i.message}", file=sys.stderr)
                return 1
            print(f"AI response imported for {len(res.response.articleSummaries)} article(s)")

        if args.generate:
            gen = generate_outputs(session, cfg, edition)
            if not gen.ok:
                print("Generation failed:", file=sys.stderr)
                for err in gen.errors:
                    print(f"  - {err}", file=sys.stderr)
                return 1
            print("Generated:")
            for p in gen.paths.values():
                print(f"  {p}")

        if args.demo:
            n = include_remaining(session, edition)
            print(f"Included the remaining {n} article(s) for the demo export")
            session.refresh(edition)

        if args.export or args.demo:
            exported = export_handoff(session, cfg, edition)
            if not exported.ok:
                print("Export failed:", file=sys.stderr)
                for err in exported.errors:
                    print(f"  - {err}", file=sys.stderr)
                return 1
            print(f"Exported: {exported.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
