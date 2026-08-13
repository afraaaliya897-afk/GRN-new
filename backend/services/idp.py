"""Azure Document Intelligence, used ONLY as a supplementary, independent confidence signal.

This is deliberately NOT part of the extraction path. The app's core design (spec section 3) is
that a vision-language model reads the document image directly — no OCR-first pipeline, because
that loses exactly the handwriting/layout context the model needs. Wiring a traditional OCR
engine into field extraction would undo that. Instead, when a reviewer opts in per batch, this
runs Azure's prebuilt-read model on the same image as an INDEPENDENT second read, and
confidence.py compares its raw text against the vision model's own transcription: strong
agreement between two independently-produced reads is a meaningful corroboration signal; a
mismatch is a reason to distrust the vision model's read of a specific document. The vision
model still owns 100% of the actual field extraction either way.
"""
import asyncio

import httpx

API_VERSION = "2024-11-30"
POLL_INTERVAL_SECONDS = 1.0
POLL_TIMEOUT_SECONDS = 20.0


class IdpError(Exception):
    pass


async def read_text(image_bytes: bytes, endpoint: str, api_key: str) -> str:
    """Submits the image to Azure Document Intelligence's prebuilt-read model and polls for
    the result, returning the full extracted text content.
    """
    base = endpoint.rstrip("/")
    analyze_url = f"{base}/documentintelligence/documentModels/prebuilt-read:analyze?api-version={API_VERSION}"
    headers = {"Ocp-Apim-Subscription-Key": api_key, "Content-Type": "application/octet-stream"}

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(analyze_url, headers=headers, content=image_bytes)
        response.raise_for_status()
        operation_location = response.headers.get("Operation-Location")
        if not operation_location:
            raise IdpError("Azure Document Intelligence did not return an Operation-Location header.")

        elapsed = 0.0
        while elapsed < POLL_TIMEOUT_SECONDS:
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
            elapsed += POLL_INTERVAL_SECONDS
            poll_response = await client.get(operation_location, headers={"Ocp-Apim-Subscription-Key": api_key})
            poll_response.raise_for_status()
            data = poll_response.json()
            status = data.get("status")
            if status == "succeeded":
                return data.get("analyzeResult", {}).get("content", "") or ""
            if status == "failed":
                raise IdpError(f"Azure Document Intelligence analysis failed: {data}")

        raise IdpError("Azure Document Intelligence analysis timed out.")
