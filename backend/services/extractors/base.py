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
    raw_text: str = ""  # full transcription of the document, used by confidence.py
    input_tokens: int = 0
    output_tokens: int = 0


def _field_properties(keys: list[str]) -> dict:
    return {
        k: {"type": ["string", "null"], "description": f"The {k.replace('_', ' ')} as printed or written on the document, or null if not present/not legible."}
        for k in keys
    }


def build_extraction_tool_schema(header_fields: list[str], line_item_fields: list[str]) -> dict:
    """One shared JSON schema for the forced tool call, used by both providers so their
    outputs are directly comparable field-for-field.
    """
    line_item_properties = _field_properties(line_item_fields)
    if "serial_number" in line_item_fields:
        # A dedicated hedge slot for serial numbers specifically (spec section 4): the model
        # writes uncertainty HERE rather than silently guessing inside `serial_number` itself,
        # which is what confidence.py's hedge override reads to force Manual Entry.
        line_item_properties["serial_number_note"] = {
            "type": ["string", "null"],
            "description": (
                "REQUIRED whenever serial_number is uncertain, illegible, or a guess — e.g. "
                "'handwriting unclear, could be 8 or 3'. Leave null only when fully legible."
            ),
        }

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
                "required": line_item_fields,  # serial_number_note is deliberately optional, not required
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
delivery/DO/LPO number, a date, buyer details, and a table of items — read handwriting \
(especially serial numbers) character by character.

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
