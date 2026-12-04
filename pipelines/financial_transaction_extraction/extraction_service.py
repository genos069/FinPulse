"""HTTP-facing wrapper around the EXISTING extraction pipeline (transaction_pipeline.TransactionPipeline).

No extraction logic lives here. This module only: validates an uploaded file with the same guards the worker
uses, calls TransactionPipeline.process_file(), and turns the result into JSON-friendly dicts.
It deliberately imports nothing web-related so it can be unit-tested without FastAPI.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from worker import input_guard                      # also puts the pipeline directory on sys.path
from worker.errors import PermanentJobError

# Same set the pipeline itself accepts (transaction_pipeline.SUPPORTED_EXTS) restricted to what the worker accepts.
CONTENT_TYPES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
MAX_FILE_BYTES = int(os.getenv("MAX_FILE_BYTES", str(10 * 1024 * 1024)))
MAX_IMAGE_PIXELS = int(os.getenv("MAX_IMAGE_PIXELS", "40000000"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "100"))
OCR_MIN_CONFIDENCE = float(os.getenv("OCR_MIN_CONFIDENCE", "40"))
OCR_REVIEW_CONFIDENCE = float(os.getenv("OCR_REVIEW_CONFIDENCE", "75"))


class ExtractionInputError(Exception):
    """The upload is unusable (HTTP 400/413/415/422). The message is safe to show to the caller."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _safe_name(filename: str, ext: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename or "document").stem).strip("._")[:60] or "document"
    return f"{stem}{ext}"


def extract_from_bytes(data: bytes, filename: str) -> dict:
    if not data:
        raise ExtractionInputError("The uploaded file is empty", 400)
    if len(data) > MAX_FILE_BYTES:
        raise ExtractionInputError(f"File is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB", 413)
    ext = Path(filename or "").suffix.lower()
    if ext not in CONTENT_TYPES:
        raise ExtractionInputError("Unsupported file type. Upload a PDF, PNG or JPG", 415)

    with tempfile.TemporaryDirectory(prefix="finpulse-") as tmp:
        path = Path(tmp) / _safe_name(filename, ext)
        path.write_bytes(data)
        try:
            input_guard.check_document(path, CONTENT_TYPES[ext], max_image_pixels=MAX_IMAGE_PIXELS,
                                       max_pdf_pages=MAX_PDF_PAGES)
        except PermanentJobError as exc:
            raise ExtractionInputError(str(exc), 422) from None

        confidence: Optional[float] = None
        if ext != ".pdf" and (OCR_MIN_CONFIDENCE > 0 or OCR_REVIEW_CONFIDENCE > 0):
            from PIL import Image
            from ocr_preprocessing import mean_confidence             # same OCR quality gate the worker applies
            with Image.open(path) as image:
                confidence = mean_confidence(image.copy())
            if confidence is None:
                raise ExtractionInputError("No readable text was found in the image", 422)
            if confidence < OCR_MIN_CONFIDENCE:
                raise ExtractionInputError("The image is too unclear to read. Upload a sharper photo or the PDF", 422)

        from transaction_pipeline import TransactionPipeline
        result = TransactionPipeline(store_path=None).process_file(str(path))   # fresh pipeline, no state kept

    transactions = [asdict(t) for t in result.transactions]
    if confidence is not None and confidence < OCR_REVIEW_CONFIDENCE:
        for t in transactions:
            t["needs_review"] = True
    return {
        "filename": filename,
        "ocr_confidence": None if confidence is None else round(confidence, 1),
        "counts": {"transactions": len(transactions), "duplicates": len(result.duplicates),
                   "discarded": len(result.discarded)},
        "transactions": transactions,
        "duplicates": result.duplicates,
        "discarded": result.discarded,
    }
