import asyncio
import logging
import signal
from typing import Any
from sqlalchemy import select, update
from app.core.config import settings
from app.db.session import async_session_factory
from app.jobs.dispatcher import JobDispatcher
from app.jobs.handlers import MarkNoReplyHandler, ProcessEmailHandler, SyncCalendarHandler, SyncMailboxHandler
from app.jobs.repository import JobRepository
from app.integrations.llm.base import AIRateLimitedError
from app.models.mailbox import MailboxAccount
from app.services.ai_pause import AI_JOB_TYPES, end_pause, get_pause, start_pause
from app.services.sources import backfill_sources

logger = logging.getLogger("relayn.worker")


def create_default_dispatcher() -> JobDispatcher:
    """Builds and registers default job handlers for the background worker."""
    dispatcher = JobDispatcher()
    if settings.MAIL_READER == "relayn":
        dispatcher.register("sync_mailbox", SyncMailboxHandler())
        dispatcher.register("process_email", ProcessEmailHandler())
    dispatcher.register("sync_calendar", SyncCalendarHandler())
    dispatcher.register("mark_no_reply", MarkNoReplyHandler())
    return dispatcher


class BackgroundWorker:
    """
    Standalone background worker:
    - Polling loop claiming queued/recoverable jobs with FOR UPDATE SKIP LOCKED
    - Independent lease heartbeat renewal task during job execution
    - Periodic scheduler for recurring mailbox sync checks
    - Graceful shutdown handling on SIGINT/SIGTERM
    """

    def __init__(
        self,
        dispatcher: JobDispatcher,
        poll_interval_seconds: float = 2.0,
        lease_duration_seconds: int = 60,
        sync_interval_seconds: int = 300,  # 5 minutes default
    ):
        self.dispatcher = dispatcher
        self.poll_interval_seconds = poll_interval_seconds
        self.lease_duration_seconds = lease_duration_seconds
        self.sync_interval_seconds = sync_interval_seconds
        self.is_running = False
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        """Signal the worker to gracefully complete in-flight tasks and exit."""
        logger.info("Worker stop requested.")
        self.is_running = False
        self._stop_event.set()

    async def run(self) -> None:
        """Main worker execution loop."""
        self.is_running = True
        self._stop_event.clear()
        logger.info("Starting Relayn Background Worker...")

        await self._prepare_existing_records()

        # Start periodic scheduler task
        scheduler_task = asyncio.create_task(self._scheduler_loop())

        try:
            while self.is_running:
                claimed = await self._claim_and_execute_one()
                if not claimed:
                    # No job claimed, wait poll interval or until stop signaled
                    try:
                        await asyncio.wait_for(
                            self._stop_event.wait(),
                            timeout=self.poll_interval_seconds,
                        )
                    except asyncio.TimeoutError:
                        pass
        finally:
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass
            logger.info("Relayn Background Worker stopped.")

    async def _prepare_existing_records(self) -> None:
        """Fill in fields added by newer versions for records stored earlier."""
        try:
            async with async_session_factory() as session:
                updated = await backfill_sources(session)
                # Left behind when Relayn was stopped in the middle of a sync. The next sync sets it again.
                await session.execute(
                    update(MailboxAccount).where(MailboxAccount.sync_status == "syncing").values(sync_status="idle")
                )
                await session.commit()
            if updated:
                logger.info("Worked out the channel of %d existing opportunities.", updated)
        except Exception as e:  # Never keep the worker from starting
            logger.error("Could not prepare existing records: %s", e)

    async def _claim_and_execute_one(self) -> bool:
        """Claims one eligible job and executes it with heartbeat protection."""
        registered_types = self.dispatcher.registered_types()
        if not registered_types:
            return False

        async with async_session_factory() as session:
            if await get_pause(session):
                # Mail and calendar still sync while Gemini work waits
                registered_types = [t for t in registered_types if t not in AI_JOB_TYPES]
                if not registered_types:
                    return False
            repo = JobRepository(session)
            job = await repo.claim_next_job(
                job_types=registered_types,
                lease_duration_seconds=self.lease_duration_seconds,
            )
            await session.commit()

            if not job:
                return False

            job_id = job.id
            lease_token = job.lease_token
            job_type = job.job_type
            payload = job.payload

        logger.info("Claimed job %s (type=%s, attempt=%s)", job_id, job_type, job.attempts)

        handler = self.dispatcher.get_handler(job_type)
        if not handler:
            async with async_session_factory() as session:
                repo = JobRepository(session)
                await repo.fail_job(job_id, lease_token, f"No handler registered for {job_type}", retryable=False)
                await session.commit()
            return True

        # Heartbeat task extends lease every 20 seconds while job executes
        heartbeat_stop = asyncio.Event()
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(job_id, lease_token, heartbeat_stop)
        )

        try:
            await handler.handle(payload)
            async with async_session_factory() as session:
                repo = JobRepository(session)
                await repo.complete_job(job_id, lease_token)
                if job_type in AI_JOB_TYPES:
                    await end_pause(session)
                await session.commit()
            logger.info("Completed job %s", job_id)
        except AIRateLimitedError as e:
            async with async_session_factory() as session:
                until = await start_pause(session, e)
                await JobRepository(session).release_job(job_id, lease_token, str(e))
                await session.commit()
            logger.warning("%s Reading emails continues at %s.", e, until.isoformat(timespec="minutes"))
        except Exception as e:
            logger.exception("Error executing job %s: %s", job_id, e)
            async with async_session_factory() as session:
                repo = JobRepository(session)
                await repo.fail_job(job_id, lease_token, str(e), retryable=True)
                await session.commit()
        finally:
            heartbeat_stop.set()
            await heartbeat_task

        return True

    async def _heartbeat_loop(self, job_id: Any, lease_token: str, stop_event: asyncio.Event) -> None:
        """Extends lease every 20 seconds."""
        renewal_interval = max(5, self.lease_duration_seconds // 3)
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=renewal_interval)
            except asyncio.TimeoutError:
                async with async_session_factory() as session:
                    repo = JobRepository(session)
                    renewed = await repo.renew_lease(job_id, lease_token, extension_seconds=self.lease_duration_seconds)
                    await session.commit()
                    if not renewed:
                        logger.warning("Failed to renew lease for job %s; stopping heartbeat.", job_id)
                        break

    async def _scheduler_loop(self) -> None:
        """Enqueues the recurring jobs right after start, then once per interval."""
        logger.info("Worker scheduler loop started (interval: %ds)", self.sync_interval_seconds)
        while self.is_running:
            try:
                await self.enqueue_recurring_jobs()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in scheduler loop: %s", e)
            try:
                await asyncio.sleep(self.sync_interval_seconds)
            except asyncio.CancelledError:
                break

    async def enqueue_recurring_jobs(self) -> None:
        """Queue the syncs and the check for silent companies, unless the previous run is still pending."""
        async with async_session_factory() as session:
            generation = (
                await session.execute(select(MailboxAccount.generation).limit(1))
            ).scalar_one_or_none() or 1
            repo = JobRepository(session)
            # Ahead of reading emails (2), or a long first import would keep new mail out for hours
            # The check for silent companies comes last (1), once the new mail has been read
            for job_type, priority in (("sync_mailbox", 3), ("sync_calendar", 3), ("mark_no_reply", 1)):
                if job_type == "sync_mailbox" and settings.MAIL_READER == "claude":
                    continue
                await repo.enqueue(
                    job_type=job_type,
                    payload={"trigger": "scheduled"},
                    unique_key=f"scheduled_{job_type}",
                    generation=generation,
                    priority=priority,
                    recurring=True,
                )
            await session.commit()
            logger.debug("Recurring sync jobs enqueued.")


async def main():
    """Main worker process entrypoint."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    dispatcher = create_default_dispatcher()
    worker = BackgroundWorker(dispatcher=dispatcher)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            # Signal handling on Windows
            pass

    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
