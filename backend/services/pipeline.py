"""Per-document processing pipeline: preprocess -> extract -> score -> persist.

This is what queue_manager hands each admitted document to. Kept as a single function so
the retry/backoff, status transitions, and persistence all happen in one obvious place —
splitting this further would just scatter state transitions across files for no benefit at
this scale.
"""
import asyncio
import io
import logging
from datetime import datetime

import anthropic
import openai
from sqlalchemy.orm import Session

from backend.config import Settings, get_settings
from backend.database import SessionLocal
from backend.models import ApiUsageLog, Document
from backend.services import confidence as confidence_service
from backend.services import idp as idp_service
from backend.services import preprocessing
from backend.services.extractors import get_extractor
from backend.services.field_definitions import split_by_scope
from backend.services.usage_cost import estimate_cost_usd

logger = logging.getLogger("grn.pipeline")

RATE_LIMIT_RETRY_DELAY_SECONDS = 3.0


async def process_document(document_id: str) -> None:
    settings = get_settings()
    db: Session = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if doc is None:
            logger.warning("process_document called for missing document %s", document_id)
            return

        doc.status = "processing"
        doc.started_at = datetime.utcnow()
        db.commit()

        try:
            with open(doc.stored_path, "rb") as f:
                file_bytes = f.read()

            pre = preprocessing.preprocess_upload(file_bytes, doc.content_type)
            extractor = get_extractor(doc.model_used, settings)
            header_fields, line_item_fields = split_by_scope(doc.requested_fields)

            extraction = await _extract_with_retry(db, doc, extractor, pre.image, header_fields, line_item_fields)
            idp_text, idp_status = await _run_idp_cross_check(doc, pre.image, settings)

            conf = confidence_service.score_extraction(
                extraction, header_fields, line_item_fields, pre.quality_score, idp_text=idp_text, idp_status=idp_status
            )

            doc.extracted_fields = {
                "header": extraction.header,
                "line_items": extraction.line_items,
                "header_uncertain_fields": extraction.header_uncertain_fields,
            }
            doc.raw_text_transcription = extraction.raw_text
            doc.image_quality_score = pre.quality_score
            doc.confidence_score = conf.score
            doc.confidence_breakdown = conf.breakdown
            doc.serial_hedge_detected = conf.serial_hedge_detected
            doc.vendor_guess = extraction.header.get("vendor_name")
            doc.status = "complete"
            doc.completed_at = datetime.utcnow()
            doc.elapsed_seconds = round((doc.completed_at - doc.started_at).total_seconds(), 2)

            db.add(
                ApiUsageLog(
                    document_id=doc.id,
                    provider=extractor.provider,
                    model=extractor.model_name,
                    input_tokens=extraction.input_tokens,
                    output_tokens=extraction.output_tokens,
                    estimated_cost_usd=estimate_cost_usd(
                        extractor.provider, extractor.model_name, extraction.input_tokens, extraction.output_tokens
                    ),
                )
            )
            db.commit()

        except Exception as exc:  # noqa: BLE001 — any failure here must still mark the doc failed, not crash the worker
            logger.exception("Extraction failed for document %s", document_id)
            doc.status = "failed"
            doc.error_message = _user_facing_error(exc)
            doc.completed_at = datetime.utcnow()
            if doc.started_at:
                doc.elapsed_seconds = round((doc.completed_at - doc.started_at).total_seconds(), 2)
            db.commit()
    finally:
        db.close()


async def _run_idp_cross_check(doc: Document, image, settings: Settings) -> tuple[str | None, str]:
    """Best-effort, opt-in only — see services/idp.py. A failure here must never fail the whole
    extraction; it just means this document's confidence score falls back to the no-IDP formula.
    """
    if not doc.idp_used:
        return None, "skipped"
    if not (settings.azure_document_intelligence_endpoint and settings.azure_document_intelligence_key):
        return None, "skipped: no Azure Document Intelligence credentials configured"
    try:
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        text = await idp_service.read_text(
            buf.getvalue(), settings.azure_document_intelligence_endpoint, settings.azure_document_intelligence_key
        )
        return text, "ok"
    except Exception as exc:  # noqa: BLE001 — a supplementary signal failing must not fail extraction
        logger.warning("IDP cross-check failed for document %s: %s", doc.id, exc)
        return None, f"failed: {exc}"


async def _extract_with_retry(db: Session, doc: Document, extractor, image, header_fields: list[str], line_item_fields: list[str]):
    """One retry with backoff on a provider rate-limit error, per spec section 6 — the UI
    should see 'temporarily busy, retrying' rather than an opaque failure.
    """
    try:
        return await extractor.extract(image, header_fields, line_item_fields)
    except (openai.RateLimitError, anthropic.RateLimitError):
        doc.status = "retrying"
        db.commit()
        await asyncio.sleep(RATE_LIMIT_RETRY_DELAY_SECONDS)
        doc.status = "processing"
        db.commit()
        return await extractor.extract(image, header_fields, line_item_fields)


QUOTA_ERROR_CODES = {"insufficient_quota", "credit_balance_exhausted"}


def _user_facing_error(exc: Exception) -> str:
    if isinstance(exc, (openai.RateLimitError, anthropic.RateLimitError)):
        # OpenAI/Anthropic both return HTTP 429 for genuine short-term rate limiting AND for
        # "this account has no API credits left" — the SDKs surface both as RateLimitError.
        # Retrying a quota-exhaustion error is pointless (it won't succeed until billing is
        # fixed), so this must not be reported as if it were a transient "try again" case.
        body = getattr(exc, "body", None)
        code = (body or {}).get("error", {}).get("code") if isinstance(body, dict) else None
        if code in QUOTA_ERROR_CODES:
            return (
                "The vision model provider account has no API credits remaining "
                "(insufficient_quota). This will keep failing until credits/billing are added "
                "to that provider account — it is not a transient rate limit."
            )
        return "The vision model provider is temporarily busy (rate limited) and the retry also failed. Please try this document again shortly."
    if isinstance(exc, (openai.APIError, anthropic.APIError)):
        return f"The vision model provider returned an error: {exc}"
    if isinstance(exc, FileNotFoundError):
        return "The uploaded file could not be found on disk (it may have been cleaned up)."
    return f"Extraction failed: {exc}"
