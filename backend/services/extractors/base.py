"""Shared interface both vision backends implement, so the rest of the app (pipeline,
confidence scoring, routers) never has to know or care which provider ran.

Design choice: both backends are prompted for STRUCTURED output via native tool/function
calling rather than asking for free-text JSON and parsing it. Free-text JSON parsing is a
common source of silent extraction failures (trailing commentary, markdown fences, truncated
JSON); tool calling makes the provider itself responsible for well-formed output.

Design choice: extraction is split into `header` (document-level fields: vendor, DO number,
buyer...) and `line_items` (a table: one object per row, e.g. description/qty/serial number).
Real GRNs are delivery tables with a variable number of rows — a flat "one value per field"
shape (the original design) silently drops every row after the first on multi-item documents.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from PIL import Image


@dataclass
class ExtractionResult:
    header: dict[str, Any] = field(default_factory=dict)  # requested header field key -> value or None
    line_items: list[dict[str, Any]] = field(default_factory=list)  # one dict per row, requested line-item keys
    header_uncertain_fields: list[dict[str, Any]] = field(default_factory=list)  # [{field, note}, ...]
    raw_text: str = ""  # full transcription of the document, used by confidence.py
    input_tokens: int = 0
    output_tokens: int = 0


def _field_properties(keys: list[str]) -> dict:
    return {
        k: {"type": ["string", "null"], "description": f"The {k.replace('_', ' ')} as printed or written on the document, or null if not present/not legible."}
        for k in keys
    }


def _uncertain_fields_property(scope_description: str) -> dict:
    """Ambiguity-hedge slot for a scope (document header, or one line item): the model writes
    uncertainty HERE rather than silently guessing inside a field's own value, which is what
    confidence.py's hedge override reads to force Manual Entry. Applies to every field, not
    just serial numbers — any handwritten value can be genuinely ambiguous, though a wrong
    serial number is usually the highest-stakes mistake on this document (see the prompt).
    """
    return {
        "type": "array",
        "description": (
            f"Fields on {scope_description} where a handwritten character could plausibly be read "
            "more than one way. Leave empty only when every requested field on this scope is "
            "unmistakable — do not flag printed/typed text you're confident about."
        ),
        "items": {
            "type": "object",
            "properties": {
                "field": {"type": "string", "description": "The field key this note is about."},
                "note": {
                    "type": "string",
                    "description": (
                        "Name the specific character position and every plausible reading, e.g. "
                        "'position 3 could be 1 or 7; position 6 could be 4 or H'. Handwritten "
                        "alphanumerics are routinely confused: 1/7/I/l, 0/O, 4/A, 8/B/3, 5/S, 6/G, 2/Z."
                    ),
                },
            },
            "required": ["field", "note"],
            "additionalProperties": False,
        },
    }


def build_extraction_tool_schema(header_fields: list[str], line_item_fields: list[str]) -> dict:
    """One shared JSON schema for the forced tool call, used by both providers so their
    outputs are directly comparable field-for-field.
    """
    line_item_properties = _field_properties(line_item_fields)
    if line_item_fields:
        line_item_properties["uncertain_fields"] = _uncertain_fields_property("this line item")

    properties: dict = {
        "raw_text_transcription": {
            "type": "string",
            "description": "A best-effort full transcription of all printed and handwritten text visible on the document.",
        }
    }
    required = ["raw_text_transcription"]

    if header_fields:
        properties["header"] = {
            "type": "object",
            "properties": _field_properties(header_fields),
            "required": header_fields,
            "additionalProperties": False,
        }
        required.append("header")
        properties["header_uncertain_fields"] = _uncertain_fields_property("the document header")

    if line_item_fields:
        properties["line_items"] = {
            "type": "array",
            "description": (
                "One entry per row of the delivery/items table. Include every row visible on the "
                "document, in order — most GRNs have more than one line item."
            ),
            "items": {
                "type": "object",
                "properties": line_item_properties,
                "required": line_item_fields,  # uncertain_fields is deliberately optional, not required
                "additionalProperties": False,
            },
        }
        required.append("line_items")

    return {
        "name": "record_extraction",
        "description": "Record the structured fields extracted from the delivery note / GRN image.",
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


EXTRACTION_PROMPT_TEMPLATE = """You are reading a scanned Goods Receipt Note / delivery note image for a construction \
company. The document may have printed vendor letterhead (sometimes Arabic + English), a \
delivery/DO/LPO number, a date, buyer details, and a table of items.

Any handwritten field can be genuinely ambiguous, not only serial numbers — though a wrong \
serial number is usually the highest-stakes mistake on this document. Read every handwritten \
value character by character, out loud in your reasoning. Handwriting routinely makes these \
pairs ambiguous: 1/7/I/l, 0/O, 4/A, 8/B/3, 5/S, 6/G, 2/Z. Do NOT silently pick the reading that \
"looks plausible" — if a character could honestly go either way, that is exactly what \
uncertain_fields exists for (header_uncertain_fields for header-level fields, uncertain_fields \
on the line item itself for table fields). A wrong value reported with full confidence is worse \
than an honest "could be X or Y".

{header_instruction}
{line_item_instruction}

If a field is genuinely not present or not legible, use null rather than guessing. Call the \
record_extraction tool with your answer."""


def build_prompt(header_fields: list[str], line_item_fields: list[str]) -> str:
    header_instruction = (
        f"Extract these document-level fields into `header`: {', '.join(header_fields)}."
        if header_fields
        else ""
    )
    line_item_instruction = (
        f"Extract these fields for EVERY row of the items table into `line_items`: "
        f"{', '.join(line_item_fields)}. Include all rows, not just the first."
        if line_item_fields
        else ""
    )
    return EXTRACTION_PROMPT_TEMPLATE.format(
        header_instruction=header_instruction, line_item_instruction=line_item_instruction
    )


class ExtractorInterface(ABC):
    provider: str
    model_name: str

    @abstractmethod
    async def extract(self, image: Image.Image, header_fields: list[str], line_item_fields: list[str]) -> ExtractionResult:
        """Run the vision model on `image`, asking it to extract the given header and
        line-item fields."""
        raise NotImplementedError
