from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import get_db_session
from backend.models import Document
from backend.schemas import DocumentStatusOut, ExtractRequest, ExtractResponse, JobsPollResponse
from backend.services import confidence as confidence_service
from backend.services.queue_manager import get_queue_manager
from backend.services.rate_limit import limiter
from backend.services.session import get_or_create_session_id

router = APIRouter(prefix="/api", tags=["jobs"])
settings = get_settings()

TERMINAL_STATUSES = {"complete", "failed"}


@router.post("/extract", response_model=ExtractResponse)
@limiter.limit(settings.extract_rate_limit)
async def start_extraction(
    request: Request,
    body: ExtractRequest,
    db: Session = Depends(get_db_session),
    session_id: str = Depends(get_or_create_session_id),
) -> ExtractResponse:
    """Kicks off extraction for an uploaded batch and returns immediately with a batch_id to
    poll — the actual model calls happen out-of-band via queue_manager, never blocking this
    request (spec section 7).
    """
    if not body.fields:
        raise HTTPException(400, "Select at least one field to extract.")

    stmt = select(Document).where(
        Document.batch_id == body.batch_id,
        Document.session_id == session_id,
        Document.status == "uploaded",
    )
    docs = list(db.scalars(stmt))
    if not docs:
        raise HTTPException(404, "No uploaded files found for this batch (they may have already been submitted).")

    queue_manager = get_queue_manager()
    document_ids = []
    for doc in docs:
        doc.requested_fields = body.fields
        doc.model_used = body.model
        doc.threshold_at_submit = body.threshold
        doc.idp_used = body.idp
        doc.status = "queued"
        document_ids.append(doc.id)
    db.commit()

    for doc_id in document_ids:
        queue_manager.submit(session_id, doc_id)

    return ExtractResponse(batch_id=body.batch_id, document_ids=document_ids)


@router.post("/documents/{document_id}/retry", response_model=ExtractResponse)
async def retry_document(document_id: str, db: Session = Depends(get_db_session)) -> ExtractResponse:
    """Requeues a failed document with its original field/model selection — the Error folder
    would otherwise be a dead end with no way to recover from a transient failure."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    if doc.status != "failed":
        raise HTTPException(400, "Only failed documents can be retried.")

    doc.status = "queued"
    doc.error_message = None
    db.commit()

    get_queue_manager().submit(doc.session_id, doc.id)
    return ExtractResponse(batch_id=doc.batch_id, document_ids=[doc.id])


@router.get("/jobs", response_model=JobsPollResponse)
async def poll_jobs(batch_id: str, db: Session = Depends(get_db_session)) -> JobsPollResponse:
    stmt = select(Document).where(Document.batch_id == batch_id).order_by(Document.created_at)
    docs = list(db.scalars(stmt))
    if not docs:
        raise HTTPException(404, "Unknown batch_id.")

    now = datetime.utcnow()  # naive UTC to match how SQLite returns stored datetimes — see models.py
    out = []
    all_done = True
    for doc in docs:
        if doc.status not in TERMINAL_STATUSES:
            all_done = False

        elapsed = doc.elapsed_seconds
        if elapsed is None and doc.started_at is not None:
            elapsed = round((now - doc.started_at).total_seconds(), 1)

        tier = None
        if doc.status == "complete":
            tier = confidence_service.tier_for(
                doc.confidence_score, doc.serial_hedge_detected, doc.threshold_at_submit, settings.review_band_width
            )

        out.append(
            DocumentStatusOut(
                id=doc.id,
                filename=doc.filename,
                vendor_guess=doc.vendor_guess,
                status=doc.status,
                confidence_score=doc.confidence_score,
                tier=tier,
                error_message=doc.error_message,
                started_at=doc.started_at,
                completed_at=doc.completed_at,
                elapsed_seconds=elapsed,
            )
        )

    return JobsPollResponse(batch_id=batch_id, documents=out, all_done=all_done)
