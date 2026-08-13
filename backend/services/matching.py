"""Stage 2 — matches each GRN line item's raw description against a linked PO's line items.

Three-tier strategy, cheapest first:
  1. Exact-cache hit (MatchMapping) — a human already confirmed this vendor's exact wording
     means this PO item. No computation, no API call.
  2. String-similarity shortlist (difflib, stdlib) — if the best candidate is an obvious match
     (score >= AUTO_MATCH_THRESHOLD), auto-assign without spending an LLM call on the easy case.
  3. LLM disambiguation — only for the genuinely ambiguous remainder, given a short candidate
     list (not the whole PO) so the prompt stays small. Text-only; this never touches an image,
     so it deliberately does NOT go through ExtractorInterface (that abstraction is for vision
     calls specifically).

This is triggered on-demand from the review screen (see routers/results.py's /match endpoint),
never automatically during Stage 1 extraction — keeps the original extraction speed guarantee
intact and puts the extra API spend under the reviewer's control.
"""
import difflib
import json
import re
from dataclasses import asdict, dataclass
from typing import Any

import anthropic
import openai
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.models import MatchMapping

AUTO_MATCH_THRESHOLD = 0.92
SHORTLIST_SIZE = 5

MATCH_TOOL_SCHEMA = {
    "name": "record_match",
    "description": "Pick which candidate PO line item (if any) the delivered item description refers to.",
    "parameters": {
        "type": "object",
        "properties": {
            "matched_item_id": {
                "type": ["string", "null"],
                "description": "The item_id of the best-matching candidate, or null if none of them plausibly refer to the same item.",
            },
            "confidence": {"type": "number", "description": "0.0-1.0 confidence in the match."},
            "reasoning": {"type": "string", "description": "One short sentence explaining the choice."},
        },
        "required": ["matched_item_id", "confidence", "reasoning"],
        "additionalProperties": False,
    },
}


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


@dataclass
class MatchCandidate:
    item_id: str
    description: str
    score: float


def shortlist_candidates(raw_description: str, po_items: list[dict], top_n: int = SHORTLIST_SIZE) -> list[MatchCandidate]:
    query = normalize(raw_description)
    scored = []
    for item in po_items:
        item_id = str(item.get("item_id") or item.get("item_description") or "")
        desc = item.get("item_description", "")
        score = difflib.SequenceMatcher(None, query, normalize(desc)).ratio()
        scored.append(MatchCandidate(item_id=item_id, description=desc, score=round(score, 4)))
    scored.sort(key=lambda c: c.score, reverse=True)
    return scored[:top_n]


def lookup_cached_match(db: Session, vendor: str | None, raw_description: str, po_number: str) -> MatchMapping | None:
    stmt = select(MatchMapping).where(
        MatchMapping.vendor == (vendor or ""),
        MatchMapping.raw_text == normalize(raw_description),
        MatchMapping.po_number == po_number,
    )
    return db.scalars(stmt).first()


def save_confirmed_match(db: Session, vendor: str | None, raw_description: str, po_number: str, po_item_id: str, po_item_description: str) -> None:
    """Only called when a human explicitly confirms a match — an unverified LLM/string-
    similarity guess must never populate this cache, or a bad guess would silently repeat."""
    existing = lookup_cached_match(db, vendor, raw_description, po_number)
    if existing:
        existing.po_item_id = po_item_id
        existing.po_item_description = po_item_description
    else:
        db.add(
            MatchMapping(
                vendor=vendor or "",
                raw_text=normalize(raw_description),
                po_number=po_number,
                po_item_id=po_item_id,
                po_item_description=po_item_description,
            )
        )
    db.commit()


async def _llm_disambiguate(
    raw_description: str, candidates: list[MatchCandidate], provider: str, model_name: str, api_key: str
) -> dict[str, Any]:
    candidate_lines = "\n".join(f"- id={c.item_id}: {c.description}" for c in candidates)
    prompt = (
        f'A delivery note lists this item: "{raw_description}"\n\n'
        f"Candidate purchase-order line items:\n{candidate_lines}\n\n"
        "Which candidate (if any) is the same physical item, allowing for wording differences "
        "(abbreviations, model numbers, reordered words)? Call record_match with your answer."
    )

    if provider == "openai":
        client = openai.AsyncOpenAI(api_key=api_key)
        response = await client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": prompt}],
            tools=[{"type": "function", "function": MATCH_TOOL_SCHEMA}],
            tool_choice={"type": "function", "function": {"name": "record_match"}},
            temperature=0,
            max_tokens=300,
        )
        return json.loads(response.choices[0].message.tool_calls[0].function.arguments)

    client = anthropic.AsyncAnthropic(api_key=api_key)
    anthropic_tool = {
        "name": MATCH_TOOL_SCHEMA["name"],
        "description": MATCH_TOOL_SCHEMA["description"],
        "input_schema": MATCH_TOOL_SCHEMA["parameters"],
    }
    response = await client.messages.create(
        model=model_name,
        max_tokens=300,
        tools=[anthropic_tool],
        tool_choice={"type": "tool", "name": "record_match"},
        messages=[{"role": "user", "content": prompt}],
    )
    tool_use = next(block for block in response.content if block.type == "tool_use")
    return tool_use.input


async def match_line_item(
    db: Session,
    vendor: str | None,
    raw_description: str,
    po_number: str,
    po_items: list[dict],
    provider: str,
    model_name: str,
    api_key: str,
) -> dict[str, Any]:
    cached = lookup_cached_match(db, vendor, raw_description, po_number)
    if cached:
        return {
            "match_status": "matched",
            "matched_po_item_id": cached.po_item_id,
            "matched_po_description": cached.po_item_description,
            "match_confidence": 1.0,
            "match_candidates": [],
            "match_source": "cache",
        }

    if not (raw_description or "").strip() or not po_items:
        return {
            "match_status": "unmatched",
            "matched_po_item_id": None,
            "matched_po_description": None,
            "match_confidence": None,
            "match_candidates": [],
            "match_source": "none",
        }

    candidates = shortlist_candidates(raw_description, po_items)
    top = candidates[0]
    if top.score >= AUTO_MATCH_THRESHOLD:
        return {
            "match_status": "matched",
            "matched_po_item_id": top.item_id,
            "matched_po_description": top.description,
            "match_confidence": top.score,
            "match_candidates": [asdict(c) for c in candidates],
            "match_source": "string_similarity",
        }

    try:
        result = await _llm_disambiguate(raw_description, candidates, provider, model_name, api_key)
    except (openai.OpenAIError, anthropic.AnthropicError):
        # Matching is a convenience layer on top of already-complete extraction — a provider
        # error here should degrade to "needs a human to pick," not fail the whole request.
        result = {"matched_item_id": None, "confidence": None, "reasoning": "Matching call failed."}

    matched_candidate = next((c for c in candidates if c.item_id == result.get("matched_item_id")), None)
    return {
        "match_status": "matched" if matched_candidate else "unmatched",
        "matched_po_item_id": matched_candidate.item_id if matched_candidate else None,
        "matched_po_description": matched_candidate.description if matched_candidate else None,
        "match_confidence": result.get("confidence"),
        "match_candidates": [asdict(c) for c in candidates],
        "match_source": "llm",
    }


def provider_and_key_for(model_used: str, settings: Settings) -> tuple[str, str, str]:
    """Reuses the document's own model choice for matching, so a Claude-extracted document's
    matching calls also go to Anthropic — one provider relationship per document, no surprise
    cross-provider spend."""
    if model_used == "claude":
        return "anthropic", settings.anthropic_vision_model, settings.anthropic_api_key
    return "openai", settings.openai_vision_model, settings.openai_api_key
