"""Retention cleanup: deletes raw uploaded files older than FILE_RETENTION_DAYS (spec section 8).

Runs as a background asyncio loop rather than a system cron job — keeps deployment to "just
run the app," consistent with not introducing extra infra (Celery/Redis/etc.) for a 2-3 person
tool. The extracted structured data (Document row, extracted_fields, confidence, usage logs)
is kept forever; only the original file on disk is removed, since that's the artifact the spec
calls out as not needing indefinite storage.
"""
import asyncio
import logging
import os
from datetime import datetime, timedelta

from sqlalchemy import select

from backend.database import SessionLocal
from backend.models import Document

logger = logging.getLogger("grn.cleanup")

CHECK_INTERVAL_SECONDS = 60 * 60  # hourly is plenty for a 30-day-default retention window


def delete_expired_files(retention_days: int) -> int:
    """Runs one cleanup pass synchronously; returns the number of files deleted.
    Exposed as a plain function (not just the loop) so it's easy to call directly, e.g. from
    a test or a one-off manual run.
    """
    cutoff = datetime.utcnow() - timedelta(days=retention_days)
    deleted = 0
    db = SessionLocal()
    try:
        stmt = select(Document).where(Document.file_deleted.is_(False), Document.created_at < cutoff)
        for doc in db.scalars(stmt):
            try:
                if doc.stored_path and os.path.exists(doc.stored_path):
                    os.remove(doc.stored_path)
                doc.file_deleted = True
                deleted += 1
            except OSError:
                logger.exception("Failed to delete expired file for document %s", doc.id)
        db.commit()
    finally:
        db.close()
    if deleted:
        logger.info("Retention cleanup removed %d file(s) older than %d days", deleted, retention_days)
    return deleted


async def run_cleanup_loop(retention_days: int) -> None:
    while True:
        try:
            delete_expired_files(retention_days)
        except Exception:  # noqa: BLE001 — a bad cleanup pass must not kill the loop
            logger.exception("Retention cleanup pass failed")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
