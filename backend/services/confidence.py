"""Heuristic confidence scoring and tier routing.

IMPORTANT — read before trusting this number: this is a HEURISTIC score, not a calibrated
statistical probability. Neither GPT-4o nor Claude returns a native per-field confidence
value today, so we approximate "how much should a human trust this extraction" from three
cheap signals we CAN observe:
  (a) coverage   — fraction of requested fields the model actually returned a non-null value
                    for, across BOTH the document-level header and every row of the line-item
                    table
  (b) text_completeness — how substantial the model's raw transcription is (a near-empty
                    transcription usually means the model struggled with the whole image)
  (c) image_quality — the preprocessing quality score (blur + resolution)
A document could score high here and still contain a wrong value (e.g. a confidently
misread digit) — this heuristic cannot catch that. Use the accuracy validation mode
(accuracy_log.jsonl) to measure real, ground-truth accuracy over time instead of trusting
this score as ground truth.
"""
import difflib
from dataclasses import dataclass

from backend.services.extractors.base import ExtractionResult

HEDGE_WORDS = [
    "unclear",
    "illegible",
    "possibly",
    "not legible",
    "cannot read",
    "can't read",
    "hard to read",
    "difficult to read",
    "appears to be",
    "looks like",
    "not sure",
    "uncertain",
    "unreadable",
    "smudged",
    "ambiguous",
    "guess",
    "?",
]

COVERAGE_WEIGHT = 0.5
TEXT_COMPLETENESS_WEIGHT = 0.2
IMAGE_QUALITY_WEIGHT = 0.3

# Rebalanced weights used ONLY when an IDP cross-check (services/idp.py) ran successfully for
# this document — coverage stays dominant, the other three split the remainder to make room
# for idp_agreement. Opt-in per batch, so most documents use the three-weight formula above.
IDP_COVERAGE_WEIGHT = 0.4
IDP_TEXT_COMPLETENESS_WEIGHT = 0.15
IDP_IMAGE_QUALITY_WEIGHT = 0.25
IDP_AGREEMENT_WEIGHT = 0.2

# A transcription at or above this length is treated as "fully complete" for scoring purposes.
# Below it, completeness scales down linearly. This is a rough proxy, not a real length target
# for any specific document type.
FULL_TRANSCRIPTION_CHAR_TARGET = 300


@dataclass
class ConfidenceResult:
    score: float  # 0.0-1.0
    breakdown: dict
    serial_hedge_detected: bool


def _has_hedge_language(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in HEDGE_WORDS)


def _header_coverage(header: dict, requested_header_fields: list[str]) -> float | None:
    if not requested_header_fields:
        return None
    found = sum(1 for f in requested_header_fields if header.get(f) not in (None, ""))
    return found / len(requested_header_fields)


def _line_item_coverage(line_items: list[dict], requested_line_item_fields: list[str]) -> float | None:
    if not requested_line_item_fields:
        return None
    if not line_items:
        # Line-item fields were requested but the model found no rows at all — that's a real
        # miss (virtually every GRN has at least one item row), not "not applicable".
        return 0.0
    per_row = []
    for item in line_items:
        found = sum(1 for f in requested_line_item_fields if item.get(f) not in (None, ""))
        per_row.append(found / len(requested_line_item_fields))
    return sum(per_row) / len(per_row)


def score_extraction(
    extraction: ExtractionResult,
    requested_header_fields: list[str],
    requested_line_item_fields: list[str],
    image_quality_score: float,
    idp_text: str | None = None,
    idp_status: str = "skipped",
) -> ConfidenceResult:
    """`idp_text` is the independent OCR read from services/idp.py, if the reviewer opted into
    the IDP cross-check for this batch and it succeeded — see that module's docstring for why
    this is a corroboration signal, not a second extraction path. `idp_status` records why it's
    missing when it is ("skipped" = not requested, "failed: ..." = requested but errored), so
    the breakdown is honest about what actually ran rather than silently omitting the field.
    """
    header_cov = _header_coverage(extraction.header, requested_header_fields)
    line_item_cov = _line_item_coverage(extraction.line_items, requested_line_item_fields)

    # Average whichever scopes were actually requested — a run that only asked for header
    # fields shouldn't be penalized for not having line items scored.
    scope_scores = [s for s in (header_cov, line_item_cov) if s is not None]
    coverage = sum(scope_scores) / len(scope_scores) if scope_scores else 1.0

    text_completeness = min(len(extraction.raw_text.strip()) / FULL_TRANSCRIPTION_CHAR_TARGET, 1.0)

    idp_agreement = None
    if idp_text and idp_text.strip():
        idp_agreement = difflib.SequenceMatcher(
            None, extraction.raw_text.strip().lower(), idp_text.strip().lower()
        ).ratio()

    if idp_agreement is not None:
        score = (
            IDP_COVERAGE_WEIGHT * coverage
            + IDP_TEXT_COMPLETENESS_WEIGHT * text_completeness
            + IDP_IMAGE_QUALITY_WEIGHT * image_quality_score
            + IDP_AGREEMENT_WEIGHT * idp_agreement
        )
        weights_used = {
            "coverage": IDP_COVERAGE_WEIGHT,
            "text_completeness": IDP_TEXT_COMPLETENESS_WEIGHT,
            "image_quality": IDP_IMAGE_QUALITY_WEIGHT,
            "idp_agreement": IDP_AGREEMENT_WEIGHT,
        }
    else:
        score = (
            COVERAGE_WEIGHT * coverage
            + TEXT_COMPLETENESS_WEIGHT * text_completeness
            + IMAGE_QUALITY_WEIGHT * image_quality_score
        )
        weights_used = {
            "coverage": COVERAGE_WEIGHT,
            "text_completeness": TEXT_COMPLETENESS_WEIGHT,
            "image_quality": IMAGE_QUALITY_WEIGHT,
        }
    score = round(min(max(score, 0.0), 1.0), 4)

    # Hedge override — spec section 4's serial-number rule generalized to every field (the
    # column/param are still named "serial" for historical reasons, but this fires for ANY
    # flagged handwritten field): never silently trust a hedged handwritten value just because
    # the overall numeric score happens to be high. Checked two ways per field/row: either the
    # model wrote hedge language directly INTO the field's own value, or it used the dedicated
    # uncertain_fields / header_uncertain_fields slot (extractors/base.py).
    serial_hedge_detected = bool(extraction.header_uncertain_fields)
    if not serial_hedge_detected:
        for f in requested_header_fields:
            if _has_hedge_language(str(extraction.header.get(f) or "")):
                serial_hedge_detected = True
                break
    if not serial_hedge_detected:
        for item in extraction.line_items:
            if item.get("uncertain_fields"):
                serial_hedge_detected = True
                break
            if any(_has_hedge_language(str(item.get(f) or "")) for f in requested_line_item_fields):
                serial_hedge_detected = True
                break

    breakdown = {
        "coverage": round(coverage, 4),
        "header_coverage": round(header_cov, 4) if header_cov is not None else None,
        "line_item_coverage": round(line_item_cov, 4) if line_item_cov is not None else None,
        "text_completeness": round(text_completeness, 4),
        "image_quality": round(image_quality_score, 4),
        "idp_agreement": round(idp_agreement, 4) if idp_agreement is not None else None,
        "idp_status": idp_status,
        "weights": weights_used,
        "note": "Heuristic score — not a calibrated probability. See module docstring.",
    }

    return ConfidenceResult(score=score, breakdown=breakdown, serial_hedge_detected=serial_hedge_detected)


def tier_for(confidence_score: float | None, serial_hedge_detected: bool, threshold: int, review_band_width: int) -> str:
    """Compute Auto-Approve / Needs Review / Manual Entry at READ time from a stored score.

    Kept separate from scoring on purpose: this lets the Results screen's threshold slider
    re-bucket already-processed documents instantly without re-running extraction.
    """
    if confidence_score is None:
        return "manual_entry"
    if serial_hedge_detected:
        return "manual_entry"

    pct = confidence_score * 100
    if pct >= threshold:
        return "auto_approved"
    if pct >= threshold - review_band_width:
        return "needs_review"
    return "manual_entry"
