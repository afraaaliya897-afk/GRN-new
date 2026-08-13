import base64
import json
from io import BytesIO

from openai import AsyncOpenAI
from PIL import Image

from backend.services.extractors.base import (
    ExtractionResult,
    ExtractorInterface,
    build_extraction_tool_schema,
    build_prompt,
)


def _image_to_data_url(image: Image.Image) -> str:
    # PNG (lossless) rather than JPEG: accuracy is the top priority per spec, and JPEG
    # compression artifacts can blur exactly the fine handwriting strokes we most need to
    # read correctly. The larger payload is an accepted cost/speed tradeoff.
    buf = BytesIO()
    image.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


class OpenAIVisionExtractor(ExtractorInterface):
    provider = "openai"

    def __init__(self, api_key: str, model_name: str = "gpt-4o"):
        self.model_name = model_name
        self._client = AsyncOpenAI(api_key=api_key)

    async def extract(self, image: Image.Image, header_fields: list[str], line_item_fields: list[str]) -> ExtractionResult:
        tool_schema = build_extraction_tool_schema(header_fields, line_item_fields)
        prompt = build_prompt(header_fields, line_item_fields)
        data_url = _image_to_data_url(image)

        response = await self._client.chat.completions.create(
            model=self.model_name,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
                    ],
                }
            ],
            tools=[{"type": "function", "function": tool_schema}],
            tool_choice={"type": "function", "function": {"name": "record_extraction"}},
            temperature=0,
            max_tokens=4000,
        )

        message = response.choices[0].message
        call = message.tool_calls[0]
        args = json.loads(call.function.arguments)

        usage = response.usage
        return ExtractionResult(
            header=args.get("header", {}) or {},
            line_items=args.get("line_items", []) or [],
            header_uncertain_fields=args.get("header_uncertain_fields", []) or [],
            raw_text=args.get("raw_text_transcription", "") or "",
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
        )
