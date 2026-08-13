import csv
import io
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import get_db_session
from backend.models import Document, PurchaseOrder
from backend.schemas import ConfirmMatchRequest, CorrectionRequest, DocumentDetailOut, ResultOut, ResultsResponse, ResultsSummary
from backend.services import confidence as confidence_service
from backend.services import matching as matching_service
from backend.services import preprocessing
from backend.services.field_definitions import all_keys_by_scope, split_by_scope

router = APIRouter(prefix="/api", tags=["results"])
settings = get_settings()

DISPLAYED_STATUSES = ("complete", "failed")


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
        linked_po_number=doc.header_value("lpo_number"),
        matching_status=doc.matching_status,
        matching_result=doc.matching_result,
        idp_used=doc.idp_used,
    )


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: str, db: Session = Depends(get_db_session)) -> Response:
    """Permanently removes a document — original file, extraction results, and matching
    history. Available regardless of tier (auto-approved/needs review/manual entry) or status,
    since a reviewer may want to discard a bad upload at any stage.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    if not doc.file_deleted and os.path.exists(doc.stored_path):
        os.remove(doc.stored_path)
    db.delete(doc)
    db.commit()
    return Response(status_code=204)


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


@router.post("/documents/{document_id}/match", response_model=DocumentDetailOut)
async def run_matching(document_id: str, db: Session = Depends(get_db_session)) -> DocumentDetailOut:
    """Stage 2, on-demand only (never automatic — see services/matching.py module docstring).
    Matches every line item against the PO linked via the document's lpo_number header field.
    """
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")
    if doc.status != "complete":
        raise HTTPException(400, "Matching requires a completed extraction.")

    po_number = doc.header_value("lpo_number")
    if not po_number:
        raise HTTPException(400, "This document has no LPO/PO number extracted — nothing to match against.")
    po = db.scalars(select(PurchaseOrder).where(PurchaseOrder.po_number == po_number)).first()
    if po is None:
        raise HTTPException(404, f"No purchase order found with number '{po_number}'. Create one first.")

    vendor = doc.header_value("vendor_name")
    provider, model_name, api_key = matching_service.provider_and_key_for(doc.model_used, settings)
    if not api_key:
        raise HTTPException(400, f"No API key configured for {provider} — matching needs the same provider as extraction.")

    results = []
    for item in doc.line_items():
        raw_description = item.get("item_description", "")
        match = await matching_service.match_line_item(
            db, vendor, raw_description, po_number, po.line_items or [], provider, model_name, api_key
        )
        results.append(match)

    doc.matching_result = results
    doc.matching_status = "complete"
    db.commit()
    return await get_document(document_id, None, db)


@router.post("/documents/{document_id}/match/{line_index}/confirm", response_model=DocumentDetailOut)
async def confirm_match(document_id: str, line_index: int, body: ConfirmMatchRequest, db: Session = Depends(get_db_session)) -> DocumentDetailOut:
    """A human picking/confirming a match — the only path that writes to the MatchMapping
    cache (services/matching.py), so the cache never compounds an unverified guess."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")

    po_number = doc.header_value("lpo_number")
    if not po_number:
        raise HTTPException(400, "This document has no linked PO number.")
    po = db.scalars(select(PurchaseOrder).where(PurchaseOrder.po_number == po_number)).first()
    if po is None:
        raise HTTPException(404, f"No purchase order found with number '{po_number}'.")
    po_item = next((i for i in (po.line_items or []) if str(i.get("item_id") or i.get("item_description")) == body.po_item_id), None)
    if po_item is None:
        raise HTTPException(404, "That PO line item was not found.")

    line_items = doc.line_items()
    if not (0 <= line_index < len(line_items)):
        raise HTTPException(404, "That line item index is out of range.")

    results = list(doc.matching_result or [{} for _ in line_items])
    while len(results) <= line_index:
        results.append({})
    results[line_index] = {
        "match_status": "confirmed",
        "matched_po_item_id": body.po_item_id,
        "matched_po_description": po_item.get("item_description"),
        "match_confidence": 1.0,
        "match_candidates": results[line_index].get("match_candidates", []) if line_index < len(results) else [],
        "match_source": "human",
    }
    doc.matching_result = results
    db.commit()

    matching_service.save_confirmed_match(
        db,
        doc.header_value("vendor_name"),
        line_items[line_index].get("item_description", ""),
        po_number,
        body.po_item_id,
        po_item.get("item_description", ""),
    )
    return await get_document(document_id, None, db)
