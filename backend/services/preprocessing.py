"""Image preprocessing: PDF rasterization + denoise/contrast/upscale + a quality score.

Design tradeoff (accuracy vs. portability): the spec names `pdf2image`, but that library
shells out to system Poppler binaries which aren't pip-installable and need manual PATH
setup on Windows. We use PyMuPDF (`fitz`) instead — a pure pip package with its own bundled
PDF engine, no external binary. Output is the same thing preprocessing needs: a PIL image
per page. See LIMITATIONS.md.

Design tradeoff (accuracy vs. cost/speed): this preprocessing step runs on every image before
the model call. It's cheap (tens of milliseconds) relative to the ~8-15s model call, so we
always apply it rather than trying to detect "good enough" scans and skip it — the spec calls
out poor scan quality as the single biggest accuracy killer, so we'd rather always pay the
small preprocessing cost than risk missing a borderline-bad scan.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

import cv2
import fitz  # PyMuPDF
import numpy as np
from PIL import Image

MIN_HEIGHT_PX = 1000  # below this, we upscale — spec section 4
PDF_RENDER_DPI = 200


@dataclass
class PreprocessResult:
    image: Image.Image  # preprocessed, ready to send to the vision model
    quality_score: float  # 0.0-1.0 heuristic, feeds confidence.py
    was_upscaled: bool
    original_size: tuple[int, int]


def load_first_page_as_image(file_bytes: bytes, content_type: str) -> Image.Image:
    """Rasterize a PDF's first page, or just decode an image file.

    Only the first page is used for PDFs — GRNs in this workflow are single-page delivery
    notes. Multi-page PDFs will only have page 1 processed; see LIMITATIONS.md.
    """
    if content_type == "application/pdf" or file_bytes[:4] == b"%PDF":
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        try:
            page = doc[0]
            zoom = PDF_RENDER_DPI / 72
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            mode = "RGB" if pix.n < 4 else "RGBA"
            img = Image.frombytes(mode, (pix.width, pix.height), pix.samples)
            return img.convert("RGB")
        finally:
            doc.close()
    return Image.open(BytesIO(file_bytes)).convert("RGB")


def _blur_score(gray: np.ndarray) -> float:
    """Variance of the Laplacian — a standard, cheap focus/sharpness proxy.

    Not a calibrated metric; just a monotonic signal we normalize into a 0-1 range for the
    confidence heuristic. Higher = sharper.
    """
    variance = cv2.Laplacian(gray, cv2.CV_64F).var()
    # Empirically, crisp scans land >500, heavily blurred ones <50. Clamp+normalize to 0-1.
    return float(np.clip(variance / 500.0, 0.0, 1.0))


def _resolution_score(height: int) -> float:
    return float(np.clip(height / MIN_HEIGHT_PX, 0.0, 1.0))


def preprocess_image(image: Image.Image) -> PreprocessResult:
    original_size = image.size  # (w, h)
    arr = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

    gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    blur = _blur_score(gray)
    resolution = _resolution_score(arr.shape[0])
    quality_score = round(0.6 * blur + 0.4 * resolution, 4)

    # Denoise (color-preserving) — helps handwriting/serial numbers stand out from scan noise.
    arr = cv2.fastNlMeansDenoisingColored(arr, None, h=7, hColor=7, templateWindowSize=7, searchWindowSize=21)

    # CLAHE contrast enhancement on the L channel only (LAB space), so colors aren't distorted.
    lab = cv2.cvtColor(arr, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l = clahe.apply(l)
    arr = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)

    was_upscaled = False
    h, w = arr.shape[:2]
    if h < MIN_HEIGHT_PX:
        scale = MIN_HEIGHT_PX / h
        arr = cv2.resize(arr, (int(w * scale), MIN_HEIGHT_PX), interpolation=cv2.INTER_CUBIC)
        was_upscaled = True

    result_image = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB))
    return PreprocessResult(
        image=result_image,
        quality_score=quality_score,
        was_upscaled=was_upscaled,
        original_size=original_size,
    )


def preprocess_upload(file_bytes: bytes, content_type: str) -> PreprocessResult:
    image = load_first_page_as_image(file_bytes, content_type)
    return preprocess_image(image)
