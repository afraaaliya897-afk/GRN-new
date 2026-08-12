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
) -> ConfidenceResult:
    header_cov = _header_coverage(extraction.header, requested_header_fields)
    line_item_cov = _line_item_coverage(extraction.line_items, requested_line_item_fields)

    # Average whichever scopes were actually requested — a run that only asked for header
    # fields shouldn't be penalized for not having line items scored.
    scope_scores = [s for s in (header_cov, line_item_cov) if s is not None]
    coverage = sum(scope_scores) / len(scope_scores) if scope_scores else 1.0

    text_completeness = min(len(extraction.raw_text.strip()) / FULL_TRANSCRIPTION_CHAR_TARGET, 1.0)

    score = (
        COVERAGE_WEIGHT * coverage
        + TEXT_COMPLETENESS_WEIGHT * text_completeness
        + IMAGE_QUALITY_WEIGHT * image_quality_score
    )
    score = round(min(max(score, 0.0), 1.0), 4)

    # Serial number hedge override — spec section 4: never silently trust a hedged handwritten
    # serial number just because the overall numeric score happens to be high. Checked against
    # every line item: either the model wrote hedge language directly INTO serial_number (as it
    # does when it truly can't read it), or it used the dedicated serial_number_note slot.
    serial_hedge_detected = False
    if "serial_number" in requested_line_item_fields:
        for item in extraction.line_items:
            serial_value = str(item.get("serial_number") or "")
            serial_note = str(item.get("serial_number_note") or "")
            if _has_hedge_language(serial_value) or _has_hedge_language(serial_note):
                serial_hedge_detected = True
                break

    breakdown = {
        "coverage": round(coverage, 4),
        "header_coverage": round(header_cov, 4) if header_cov is not None else None,
        "line_item_coverage": round(line_item_cov, 4) if line_item_cov is not None else None,
        "text_completeness": round(text_completeness, 4),
        "image_quality": round(image_quality_score, 4),
        "weights": {
            "coverage": COVERAGE_WEIGHT,
            "text_completeness": TEXT_COMPLETENESS_WEIGHT,
            "image_quality": IMAGE_QUALITY_WEIGHT,
        },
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
