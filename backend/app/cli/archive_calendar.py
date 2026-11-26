"""CLI to run Google Calendar event archiving and synchronization."""

import argparse
import asyncio
import logging

from app.db.session import async_session_factory
from app.services.calendar_archive import archive_all_configured_calendars, archive_calendar_events

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


async def main():
    parser = argparse.ArgumentParser(description="Archive Google Calendar events into database.")
    parser.add_argument("--calendar-id", help="Optional specific calendar ID to sync")
    parser.add_argument("--days-back", type=int, default=30, help="Number of past days to look back (default: 30)")
    parser.add_argument("--days-forward", type=int, default=30, help="Number of future days to look ahead (default: 30)")
    args = parser.parse_args()

    async with async_session_factory() as session:
        if args.calendar_id:
            results = [await archive_calendar_events(
                session=session,
                calendar_id=args.calendar_id,
                days_back=args.days_back,
                days_forward=args.days_forward,
            )]
        else:
            results = await archive_all_configured_calendars(
                session=session,
                days_back=args.days_back,
                days_forward=args.days_forward,
            )

    print("\n=== CALENDAR ARCHIVE SYNC RESULTS ===")
    for r in results:
        status_str = "SUCCESS" if r.get("success") else "FAILED"
        print(f"[{status_str}] Calendar: {r.get('calendar_summary') or r.get('calendar_id')}")
        print(f"  ID: {r.get('calendar_id')}")
        print(f"  Range: {r.get('start_date')} to {r.get('end_date')}")
        print(f"  Scanned: {r.get('scanned_count')} | Inserted: {r.get('inserted_count')} | Updated: {r.get('updated_count')} | Skipped: {r.get('skipped_count')}")
        if r.get("error"):
            print(f"  Error: {r.get('error')}")
        print("-" * 50)


if __name__ == "__main__":
    asyncio.run(main())
