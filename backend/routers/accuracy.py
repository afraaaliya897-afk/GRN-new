import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import get_db_session
from backend.models import Document
from backend.routers.results import _merge_corrections, get_document
from backend.schemas import AccuracyLogRequest, DocumentDetailOut

router = APIRouter(prefix="/api", tags=["accuracy"])
settings = get_settings()


@router.post("/accuracy/log", response_model=DocumentDetailOut)
async def log_accuracy(body: AccuracyLogRequest, db: Session = Depends(get_db_session)) -> DocumentDetailOut:
    """Accuracy validation mode (spec section 4): a human marks each extracted field
    correct/incorrect — header fields directly, line-item fields via `line_item_index`. Every
    judgment is appended to accuracy_log.jsonl — one line per field, per document, per review —
    so scripts/summarize_accuracy.py can compute real measured accuracy per model/vendor over
    time instead of anyone having to guess at it.
    """
    doc = db.get(Document, body.document_id)
    if doc is None:
        raise HTTPException(404, "Document not found.")

    timestamp = datetime.now(timezone.utc).isoformat()
    lines = []
    header_corrections: dict = {}
    # Start from the document's CURRENT line items (extracted or already-corrected) so marking
    # one row's field incorrect doesn't clobber the rest of the table.
    line_items = [dict(item) for item in doc.line_items()]

    for result in body.results:
        lines.append(
            json.dumps(
                {
                    "timestamp": timestamp,
                    "document_id": doc.id,
                    "vendor": doc.vendor_guess,
                    "model": doc.model_used,
                    "field": result.field,
                    "line_item_index": result.line_item_index,
                    "extracted_value": result.extracted_value,
                    "is_correct": result.is_correct,
                    "corrected_value": result.corrected_value,
                }
            )
        )
        if result.is_correct or result.corrected_value is None:
            continue
        if result.line_item_index is None:
            header_corrections[result.field] = result.corrected_value
        elif 0 <= result.line_item_index < len(line_items):
            line_items[result.line_item_index][result.field] = result.corrected_value

    with open(settings.accuracy_log_file, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    incoming: dict = {}
    if header_corrections:
        incoming["header"] = header_corrections
    if any(result.line_item_index is not None for result in body.results):
        incoming["line_items"] = line_items
    if incoming:
        doc.corrected_fields = _merge_corrections(doc.corrected_fields, incoming)
        db.commit()

    return await get_document(doc.id, None, db)
