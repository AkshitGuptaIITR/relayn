import argparse
import asyncio
import datetime
import logging
import sys
from pathlib import Path
from sqlalchemy import func, select, text

# Add backend directory to path if executed standalone
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.session import async_session_factory
from app.integrations.llm.base import AIRateLimitedError
from app.integrations.llm.fixtures import DeterministicFixtureProvider
from app.integrations.mailbox.gmail import SWE_CAREER_GMAIL_QUERY
from app.models.mailbox import EmailMessage, MailboxAccount
from app.services.ai_pause import start_pause
from app.services.pipeline import CareerPipelineService
from app.services.sync import MailboxSyncService

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("relayn.reset_and_sync")


async def wipe_database():
    """Truncates all career, job, and message tables."""
    logger.info("🗑️  Wiping database records...")
    async with async_session_factory() as session:
        await session.execute(
            text("""
                TRUNCATE TABLE 
                    review_proposals,
                    follow_up_tasks,
                    milestones,
                    opportunity_events,
                    opportunity_contacts,
                    opportunities,
                    contacts,
                    companies,
                    calendar_events,
                    brief_action_states,
                    email_messages,
                    jobs
                CASCADE;
            """)
        )

        # Reset mailbox account cursor and status
        stmt = select(MailboxAccount).limit(1)
        res = await session.execute(stmt)
        mb = res.scalar_one_or_none()
        if mb:
            mb.last_history_id = None
            mb.sync_status = "idle"
            mb.sync_error = None
            mb.last_synced_at = None
            mb.calendar_synced_at = None
            mb.generation += 1

        await session.commit()
    logger.info("✅ Database wiped and mailbox sync cursor reset.")


async def verify_real_gmail_connection() -> bool:
    """Verifies that real Google OAuth credentials exist in the database."""
    async with async_session_factory() as session:
        stmt = select(MailboxAccount).limit(1)
        res = await session.execute(stmt)
        mb = res.scalar_one_or_none()
        if not mb or not mb.encrypted_credentials:
            return False
        return True


def build_backfill_query(
    after_date: datetime.date | None = None,
    sent_only: bool = False,
    outreach_only: bool = False,
) -> str | None:
    """Build an optional Gmail query override for date-bounded or sent-only backfills."""
    if not after_date and not sent_only and not outreach_only:
        return None

    parts: list[str] = []
    if outreach_only:
        parts.append(f"in:sent ({SWE_CAREER_GMAIL_QUERY}) -subject:Re: -in:drafts")
    elif sent_only:
        parts.append(f"in:sent ({SWE_CAREER_GMAIL_QUERY}) -in:drafts")
    else:
        parts.append(f"({SWE_CAREER_GMAIL_QUERY})")

    if after_date:
        # Subtract 1 day so Gmail's midnight boundary never drops messages in ahead-of-UTC timezones.
        gmail_after = (after_date - datetime.timedelta(days=1)).strftime("%Y/%m/%d")
        parts.append(f"after:{gmail_after}")

    return " ".join(parts)


async def run_sync_and_pipeline(
    limit: int | None,
    synthetic: bool = False,
    query_override: str | None = None,
    advance_cursor: bool = True,
    enqueue_only: bool = False,
):
    """
    Syncs emails (via real Gmail or synthetic gateway), all of them unless `limit` is set,
    then either leaves `process_email` jobs queued for the running worker (`enqueue_only=True`)
    or executes the AI career pipeline inline for newly ingested emails.
    """
    source_name = "Synthetic Test Fixtures" if synthetic else "Real Gmail Inbox"
    logger.info(f"📥 Connecting to {source_name} to sync {f'up to {limit}' if limit else 'all matching'} emails...")
    if query_override:
        logger.info(f"🔎 Using query override: {query_override}")
    sync_service = MailboxSyncService()

    # Step 1: Sync emails into database
    count = await sync_service.sync_mailbox(
        trigger="manual_backfill" if not advance_cursor else "manual_reset",
        limit=limit or 200,
        drain_all=limit is None,
        query_override=query_override,
        advance_cursor=advance_cursor,
    )
    logger.info(f"✅ Fetched and saved {count} new emails into database.")

    if count == 0:
        logger.warning("No new emails found matching the criteria.")
        return

    if enqueue_only:
        logger.info("📬 Queued %d process_email job(s) for the background worker.", count)
        return

    # Step 2: Extract structured career intelligence for all ingested emails
    logger.info("🧠 Starting AI career extraction pipeline...")
    pipeline = CareerPipelineService(
        llm_provider=DeterministicFixtureProvider() if synthetic else None
    )

    async with async_session_factory() as session:
        stmt = select(EmailMessage.id).where(EmailMessage.is_processed.is_(False)).order_by(EmailMessage.sent_at.asc())
        res = await session.execute(stmt)
        unprocessed_ids = [row[0] for row in res.fetchall()]

    logger.info(f"📋 Found {len(unprocessed_ids)} emails to process.")
    limit_reached = False
    career_found = 0
    noise_filtered = 0

    for idx, email_id in enumerate(unprocessed_ids, start=1):
        if idx % 10 == 0 or idx == len(unprocessed_ids):
            logger.info(f"[{idx}/{len(unprocessed_ids)}] Processing emails (Career: {career_found}, Non-career: {noise_filtered})...")

        retries = 3
        for attempt in range(retries):
            try:
                success = await pipeline.process_email_message(email_id)
                if success:
                    career_found += 1
                else:
                    noise_filtered += 1
                break
            except AIRateLimitedError as e:
                async with async_session_factory() as session:
                    until = await start_pause(session, e)
                    await session.commit()
                logger.warning("%s The worker can continue at %s.", e, until.astimezone().strftime("%d %b %H:%M"))
                limit_reached = True
                break
            except Exception as e:
                err_str = str(e)
                if attempt < retries - 1 and any(k in err_str.lower() for k in ["503", "demand"]):
                    logger.warning(f"Gemini is busy on email {email_id}; backing off for 4s (attempt {attempt + 1}/{retries})...")
                    await asyncio.sleep(4)
                else:
                    logger.error(f"Failed to process email {email_id}: {e}")
                    break

        if limit_reached:
            break

        # Gentle throttle between API calls for stability
        if not synthetic:
            await asyncio.sleep(0.25)

    # Step 3: Close the jobs of processed emails. Jobs of failed emails stay queued for the worker.
    async with async_session_factory() as session:
        await session.execute(
            text("""
                UPDATE jobs 
                SET status = 'completed', completed_at = :now 
                WHERE job_type = 'process_email' AND status = 'queued'
                  AND EXISTS (
                      SELECT 1 FROM email_messages
                      WHERE is_processed AND 'process_email_' || email_messages.id = jobs.unique_key
                  )
            """),
            {"now": datetime.datetime.now(datetime.timezone.utc)},
        )
        await session.commit()
        waiting = (
            await session.execute(select(func.count(EmailMessage.id)).where(EmailMessage.is_processed.is_(False)))
        ).scalar()

    if waiting:
        logger.warning("%d emails could not be read yet. Start the worker to retry them.", waiting)
    else:
        logger.info("🎉 All emails successfully processed into career records! Queue is clean.")


async def main():
    parser = argparse.ArgumentParser(
        description="Relayn One-Time Database Reset & Mailbox Sync Script",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--limit",
        "-n",
        type=int,
        default=None,
        help="Largest number of emails to fetch. Without it, everything in the import window is fetched",
    )
    parser.add_argument(
        "--wipe-only",
        action="store_true",
        help="Only wipe the database without running any sync",
    )
    parser.add_argument(
        "--synthetic",
        action="store_true",
        help="Run against synthetic benchmark emails (300 emails) instead of real Gmail OAuth",
    )
    parser.add_argument(
        "--no-wipe",
        action="store_true",
        help="Preserve existing database records and only ingest missing emails (deduplicated)",
    )
    parser.add_argument(
        "--after",
        type=datetime.date.fromisoformat,
        default=None,
        help="Backfill emails on or after YYYY-MM-DD (e.g. 2026-11-01)",
    )
    parser.add_argument(
        "--sent-only",
        action="store_true",
        help="Only fetch sent career emails (in:sent)",
    )
    parser.add_argument(
        "--outreach-only",
        action="store_true",
        help="Only fetch initial sent cold outreach/applications (in:sent, excludes Re: replies)",
    )
    parser.add_argument(
        "--enqueue-only",
        action="store_true",
        help="Only enqueue process_email jobs for the running background worker instead of processing inline",
    )
    args = parser.parse_args()

    if not args.no_wipe:
        await wipe_database()

    if args.wipe_only:
        logger.info("Wipe-only mode completed. Exiting.")
        return

    # Step 2: Check for real Gmail credentials if not using synthetic mode
    if not args.synthetic:
        has_credentials = await verify_real_gmail_connection()
        if not has_credentials:
            logger.error(
                "❌ No real Google Gmail OAuth credentials found in the database!\n"
                "   To sync your real Gmail emails:\n"
                "     1. Connect your Google account in the UI at http://localhost:3000/settings\n"
                "     2. Run: python reset_and_sync.py\n\n"
                "   To run a clean reset and sync with the 300 synthetic benchmark emails, use:\n"
                "     python reset_and_sync.py --synthetic\n"
            )
            sys.exit(1)

    query_override = None if args.synthetic else build_backfill_query(
        after_date=args.after,
        sent_only=args.sent_only,
        outreach_only=args.outreach_only,
    )

    # Step 3: Run sync and extraction (or enqueue for background worker)
    await run_sync_and_pipeline(
        limit=args.limit,
        synthetic=args.synthetic,
        query_override=query_override,
        advance_cursor=not args.no_wipe,
        enqueue_only=args.enqueue_only,
    )


if __name__ == "__main__":
    asyncio.run(main())
