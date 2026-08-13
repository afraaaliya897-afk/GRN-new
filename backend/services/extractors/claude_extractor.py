import base64
from io import BytesIO

from anthropic import AsyncAnthropic
from PIL import Image

from backend.services.extractors.base import (
    ExtractionResult,
    ExtractorInterface,
    build_extraction_tool_schema,
    build_prompt,
)


def _image_to_b64(image: Image.Image) -> str:
    # PNG for the same reason as the OpenAI extractor: no lossy compression of handwriting.
    buf = BytesIO()
    image.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class ClaudeVisionExtractor(ExtractorInterface):
    provider = "anthropic"

    def __init__(self, api_key: str, model_name: str = "claude-sonnet-5"):
        self.model_name = model_name
        self._client = AsyncAnthropic(api_key=api_key)

    async def extract(self, image: Image.Image, header_fields: list[str], line_item_fields: list[str]) -> ExtractionResult:
        tool_schema = build_extraction_tool_schema(header_fields, line_item_fields)
        anthropic_tool = {
            "name": tool_schema["name"],
            "description": tool_schema["description"],
            "input_schema": tool_schema["parameters"],
        }
        prompt = build_prompt(header_fields, line_item_fields)
        b64 = _image_to_b64(image)

        response = await self._client.messages.create(
            # No `temperature` override: newer Claude models (with adaptive/extended
            # reasoning) reject a manual temperature and error with "temperature is
            # deprecated for this model". Tool-calling already gives us deterministic,
            # well-formed output, so we don't need it for consistency here anyway.
            model=self.model_name,
            max_tokens=4000,
            tools=[anthropic_tool],
            tool_choice={"type": "tool", "name": "record_extraction"},
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/png", "data": b64},
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        )

        tool_use = next(block for block in response.content if block.type == "tool_use")
        args = tool_use.input

        return ExtractionResult(
            header=args.get("header", {}) or {},
            line_items=args.get("line_items", []) or [],
            header_uncertain_fields=args.get("header_uncertain_fields", []) or [],
            raw_text=args.get("raw_text_transcription", "") or "",
            input_tokens=response.usage.input_tokens if response.usage else 0,
            output_tokens=response.usage.output_tokens if response.usage else 0,
        )
