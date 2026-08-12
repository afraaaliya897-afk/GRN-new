import csv
import io
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import get_db_session
from backend.models import Document
from backend.schemas import (
    CorrectionRequest,
    DashboardDocumentOut,
    DocumentDetailOut,
    QueueCounts,
    ResultOut,
    ResultsResponse,
    ResultsSummary,
)
from backend.services import confidence as confidence_service
from backend.services import preprocessing
from backend.services.field_definitions import all_keys_by_scope, split_by_scope

router = APIRouter(prefix="/api", tags=["results"])
settings = get_settings()

DISPLAYED_STATUSES = ("complete", "failed")
IN_PROGRESS_STATUSES = ("uploaded", "queued", "processing", "retrying")
FOLDER_TIERS = ("auto_approved", "needs_review", "manual_entry")


def _doc_header(doc: Document) -> dict:
    header_keys, _ = split_by_scope(doc.requested_fields)
    if not header_keys:
        header_keys = list((doc.extracted_fields or {}).get("header", {}).keys())
    return {key: doc.header_value(key) for key in header_keys}


def _tier(doc: Document, threshold: int) -> str | None:
    if doc.status != "complete":
        return None
    return confidence_service.tier_for(doc.confidence_score, doc.serial_hedge_detected, threshold, settings.review_band_width)


def _merge_corrections(existing: dict | None, incoming: dict) -> dict:
    """Header corrections merge key-by-key; a `line_items` correction replaces the whole
    table (the review UI edits/saves the full grid at once, not cell-by-cell)."""
    merged = dict(existing or {})
    if "header" in incoming:
        merged_header = dict(merged.get("header") or {})
        merged_header.update(incoming["header"])
        merged["header"] = merged_header
    if "line_items" in incoming:
        merged["line_items"] = incoming["line_items"]
    return merged


@router.get("/results", response_model=ResultsResponse)
async def get_results(threshold: int | None = None, db: Session = Depends(get_db_session)) -> ResultsResponse:
    """Tier is computed here, live, from the threshold query param — NOT stored — so moving
    the Results screen's threshold slider re-buckets every already-processed document without
    re-running any extraction (spec's acceptance criteria).
    """
    effective_threshold = threshold if threshold is not None else settings.default_auto_approve_threshold

    stmt = select(Document).where(Document.status.in_(DISPLAYED_STATUSES)).order_by(Document.created_at.desc())
    docs = list(db.scalars(stmt))

    documents = []
    counts = {"auto_approved": 0, "needs_review": 0, "manual_entry": 0}
    for doc in docs:
        tier = _tier(doc, effective_threshold)
        if tier:
            counts[tier] += 1
        documents.append(
            ResultOut(
                id=doc.id,
                filename=doc.filename,
                model_used=doc.model_used,
                status=doc.status,
                header=_doc_header(doc),
                line_items=doc.line_items(),
                confidence_score=doc.confidence_score,
                tier=tier,
                serial_hedge_detected=doc.serial_hedge_detected,
                created_at=doc.created_at,
            )
        )

    summary = ResultsSummary(
        auto_approved=counts["auto_approved"],
        needs_review=counts["needs_review"],
        manual_entry=counts["manual_entry"],
        total=len(documents),
    )
    return ResultsResponse(threshold=effective_threshold, summary=summary, documents=documents)


@router.get("/queue-counts", response_model=QueueCounts)
async def queue_counts(threshold: int | None = None, db: Session = Depends(get_db_session)) -> QueueCounts:
    """Powers the sidebar folder badges (Inbox / Auto-Approved / Needs Review / Manual Entry /
    Error). Computed live from stored statuses + confidence, same threshold-driven tiering as
    everywhere else, so it stays consistent with the document grid without a second source of
    truth."""
    effective_threshold = threshold if threshold is not None else settings.default_auto_approve_threshold
    counts = {"inbox": 0, "auto_approved": 0, "needs_review": 0, "manual_entry": 0, "error": 0}

    stmt = select(Document.status, Document.confidence_score, Document.serial_hedge_detected)
    for status, score, hedge in db.execute(stmt).all():
        if status in IN_PROGRESS_STATUSES:
            counts["inbox"] += 1
        elif status == "failed":
            counts["error"] += 1
        elif status == "complete":
            tier = confidence_service.tier_for(score, hedge, effective_threshold, settings.review_band_width)
            counts[tier] += 1

    return QueueCounts(**counts)


@router.get("/documents", response_model=list[DashboardDocumentOut])
async def list_documents(folder: str = "inbox", threshold: int | None = None, db: Session = Depends(get_db_session)) -> list[DashboardDocumentOut]:
    """One listing endpoint for every sidebar folder — Inbox shows in-progress documents (with
    live elapsed time), the tier folders show completed documents bucketed by the current
    threshold, and Error shows failures. This is what the dashboard grid and the review
    screen's prev/next queue are both built from.
    """
    effective_threshold = threshold if threshold is not None else settings.default_auto_approve_threshold
    now = datetime.utcnow()

    stmt = select(Document).order_by(Document.created_at.desc())
    docs = list(db.scalars(stmt))

    out = []
    for doc in docs:
        if folder == "inbox":
            if doc.status not in IN_PROGRESS_STATUSES:
                continue
        elif folder == "error":
            if doc.status != "failed":
                continue
        elif folder in FOLDER_TIERS:
            if doc.status != "complete" or _tier(doc, effective_threshold) != folder:
                continue
        else:
            raise HTTPException(400, f"Unknown folder '{folder}'.")

        elapsed = doc.elapsed_seconds
        if elapsed is None and doc.started_at is not None:
            elapsed = round((now - doc.started_at).total_seconds(), 1)

        out.append(
            DashboardDocumentOut(
                id=doc.id,
                filename=doc.filename,
                model_used=doc.model_used,
                status=doc.status,
                vendor_guess=doc.vendor_guess,
                header=_doc_header(doc),
                line_items=doc.line_items(),
                confidence_score=doc.confidence_score,
                tier=_tier(doc, effective_threshold),
                serial_hedge_detected=doc.serial_hedge_detected,
                error_message=doc.error_message,
                created_at=doc.created_at,
                started_at=doc.started_at,
                elapsed_seconds=elapsed,
            )
        )
    return out


@router.get("/documents/{document_id}/preview.png")
async def get_document_preview(document_id: str, db: Session = Depends(get_db_session)) -> Response:
    """Rasterizes the ORIGINAL uploaded file (PDF first page, or the image as-is) for the
    review screen's document panel — deliberately not the denoised/CLAHE/upscaled version
    used for extraction, so the reviewer sees the same thing that's actually on the paper.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    if doc.file_deleted or not os.path.exists(doc.stored_path):
        raise HTTPException(404, "The original file is no longer available (removed by retention cleanup).")

    with open(doc.stored_path, "rb") as f:
        file_bytes = f.read()
    image = preprocessing.load_first_page_as_image(file_bytes, doc.content_type)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@router.get("/export.csv")
async def export_csv(threshold: int | None = None, db: Session = Depends(get_db_session)) -> StreamingResponse:
    """One CSV row per line item (header fields repeated on each row) — the shape a
    downstream Power Automate/D365 import would expect from a delivery table. Documents with
    no line items (or none requested) still get a single row with blank item columns.
    """
    effective_threshold = threshold if threshold is not None else settings.default_auto_approve_threshold
    header_keys, line_item_keys = all_keys_by_scope()

    stmt = select(Document).where(Document.status.in_(DISPLAYED_STATUSES)).order_by(Document.created_at.desc())
    docs = list(db.scalars(stmt))

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["filename", *header_keys, *line_item_keys, "model_used", "confidence_score", "tier", "status", "created_at"]
    )
    for doc in docs:
        header_values = _doc_header(doc)
        tail = [
            doc.model_used,
            doc.confidence_score if doc.confidence_score is not None else "",
            _tier(doc, effective_threshold) or "",
            doc.status,
            doc.created_at.isoformat(),
        ]
        items = doc.line_items() or [{}]
        for item in items:
            writer.writerow(
                [
                    doc.filename,
                    *[header_values.get(k, "") or "" for k in header_keys],
                    *[item.get(k, "") or "" for k in line_item_keys],
                    *tail,
                ]
            )
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=grn_results.csv"},
    )


@router.get("/documents/{document_id}", response_model=DocumentDetailOut)
async def get_document(document_id: str, threshold: int | None = None, db: Session = Depends(get_db_session)) -> DocumentDetailOut:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    effective_threshold = threshold if threshold is not None else doc.threshold_at_submit
    return DocumentDetailOut(
        id=doc.id,
        filename=doc.filename,
        model_used=doc.model_used,
        status=doc.status,
        requested_fields=doc.requested_fields or [],
        extracted_fields=doc.extracted_fields,
        corrected_fields=doc.corrected_fields,
        raw_text_transcription=doc.raw_text_transcription,
        confidence_score=doc.confidence_score,
        confidence_breakdown=doc.confidence_breakdown,
        serial_hedge_detected=doc.serial_hedge_detected,
        tier=_tier(doc, effective_threshold),
        error_message=doc.error_message,
    )


@router.patch("/documents/{document_id}", response_model=DocumentDetailOut)
async def correct_document(document_id: str, body: CorrectionRequest, db: Session = Depends(get_db_session)) -> DocumentDetailOut:
    """Saves human corrections from the editable detail view (spec Screen 4) without touching
    extracted_fields — the original model output is preserved so accuracy can still be measured
    against it later. Body shape: {"corrected_fields": {"header": {...}, "line_items": [...]}}
    — either key is optional; header merges per-key, line_items replaces wholesale.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    doc.corrected_fields = _merge_corrections(doc.corrected_fields, body.corrected_fields)
    db.commit()
    return await get_document(document_id, None, db)
