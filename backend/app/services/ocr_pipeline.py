"""Extensible local-first OCR pipeline (PDF text extraction + Tesseract OCR).

By default, NO complete identity documents are ever sent to Gemini or any
external AI provider. Raw OCR text stays strictly in memory and is discarded
once structured fields are extracted.
"""

import io
import os
import shutil
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

from ..logging_config import get_logger
from .doc_catalog import is_ocr_supported
from .field_extractor import ExtractedFieldCandidate, extract_structured_fields

logger = get_logger("ocr")

try:
    from PIL import Image, ImageEnhance, ImageOps
except ImportError:
    Image = None
    ImageEnhance = None
    ImageOps = None

try:
    import pytesseract
except ImportError:
    pytesseract = None

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None


def _resolve_tesseract_cmd() -> Optional[str]:
    """Locate Tesseract binary across PATH and standard Linux/container locations."""
    if pytesseract is None:
        return None
    candidates = [
        os.getenv("TESSERACT_CMD", "").strip(),
        shutil.which("tesseract") or "",
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            pytesseract.pytesseract.tesseract_cmd = path
            return path
    return None


def get_ocr_status() -> Dict[str, Any]:
    """Non-secret runtime diagnostic for OCR dependencies (safe for /health)."""
    binary = _resolve_tesseract_cmd()
    langs: List[str] = []
    available = False
    if pytesseract is not None and Image is not None and binary:
        try:
            pytesseract.get_tesseract_version()
            available = True
            langs = sorted(l for l in pytesseract.get_languages(config="") if l != "osd")
        except Exception:
            available = False
    return {
        "tesseract_available": available,
        "tesseract_languages": langs,
        "pillow_available": Image is not None,
        "pytesseract_available": pytesseract is not None,
    }


@dataclass
class OcrTextResult:
    text: str
    confidence: float
    engine: str
    warnings: List[str] = field(default_factory=list)


@dataclass
class ExtractionResult:
    status: str  # PENDING_REVIEW | NOT_APPLICABLE | FAILED
    engine: str
    overall_confidence: float
    fields: List[ExtractedFieldCandidate] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class OcrProvider(Protocol):
    name: str

    def extract_text(self, content: bytes, content_type: str) -> OcrTextResult: ...


def _tesseract_langs() -> str:
    if pytesseract is None:
        return "eng"
    _resolve_tesseract_cmd()
    try:
        langs = set(pytesseract.get_languages(config=""))
        # Order matters in Tesseract 5: eng+hin preserves Latin digits/IDs (DOB, PIN, PAN, IFSC, Aadhaar)
        if "eng" in langs and "hin" in langs:
            return "eng+hin"
        if "eng" in langs:
            return "eng"
        if "hin" in langs:
            return "hin"
    except Exception:
        pass
    return "eng"


class PdfTextProvider:
    name = "pdf_text_local"

    def extract_text(self, content: bytes, _content_type: str) -> OcrTextResult:
        if PdfReader is None:
            return OcrTextResult("", 0.0, self.name, ["pypdf is not installed for local PDF extraction."])
        try:
            reader = PdfReader(io.BytesIO(content))
            chunks: List[str] = []
            for page in reader.pages[:5]:
                txt = page.extract_text() or ""
                if txt.strip():
                    chunks.append(txt)
            combined = "\n".join(chunks).strip()
            if not combined:
                return OcrTextResult(
                    "",
                    0.0,
                    self.name,
                    ["Scanned PDF detected (no embedded text). Upload a clear JPG/PNG photo for local Tesseract OCR or enter fields manually."],
                )
            return OcrTextResult(combined, 0.92, self.name)
        except Exception:
            logger.warning("Local PDF text extraction failed")
            return OcrTextResult("", 0.0, self.name, ["Could not parse PDF text locally."])


class TesseractOcrProvider:
    name = "tesseract_local"

    def _preprocess(self, raw_bytes: bytes):
        img = Image.open(io.BytesIO(raw_bytes))
        img = ImageOps.exif_transpose(img)
        if img.mode != "L":
            img = img.convert("L")
        # Upscale low-res scans for better OCR accuracy
        w, h = img.size
        if max(w, h) < 1200:
            scale = min(2.5, 1400 / max(1, max(w, h)))
            img = img.resize((int(w * scale), int(h * scale)))
        img = ImageOps.autocontrast(img)
        if ImageEnhance is not None:
            img = ImageEnhance.Sharpness(img).enhance(1.5)
        return img

    def extract_text(self, content: bytes, _content_type: str) -> OcrTextResult:
        if Image is None or pytesseract is None:
            return OcrTextResult(
                "",
                0.0,
                self.name,
                ["Local OCR libraries (Pillow/pytesseract) are not installed."],
            )
        _resolve_tesseract_cmd()
        try:
            pytesseract.get_tesseract_version()
        except Exception:
            return OcrTextResult(
                "",
                0.0,
                self.name,
                ["Tesseract OCR binary is not available on this server. Please enter fields manually."],
            )

        try:
            img = self._preprocess(content)
            lang = _tesseract_langs()
            data = pytesseract.image_to_data(
                img,
                lang=lang,
                config="--oem 3 --psm 6",
                output_type=pytesseract.Output.DICT,
            )
            # Reconstruct lines preserving layout while computing average word confidence
            lines_map = {}
            confs: List[float] = []
            n = len(data.get("text", []))
            for i in range(n):
                word = (data["text"][i] or "").strip()
                if not word:
                    continue
                try:
                    c = float(data["conf"][i])
                except (ValueError, TypeError):
                    c = -1.0
                if c >= 0:
                    confs.append(c / 100.0)
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                lines_map.setdefault(key, []).append(word)

            reconstructed = "\n".join(" ".join(words) for words in lines_map.values())
            avg_conf = sum(confs) / len(confs) if confs else 0.0
            warnings: List[str] = []
            if avg_conf < 0.70 and reconstructed.strip():
                warnings.append("Low OCR confidence — please carefully verify every extracted field.")
            if not reconstructed.strip():
                warnings.append("No readable text detected. Try uploading a sharper, well-lit image.")
            return OcrTextResult(reconstructed, round(avg_conf, 2), f"{self.name}:{lang}", warnings)
        except Exception:
            logger.warning("Local Tesseract OCR processing failed")
            return OcrTextResult("", 0.0, self.name, ["Image OCR failed; please review and enter fields manually."])


def run_document_extraction(
    content: bytes,
    content_type: str,
    category: str,
) -> ExtractionResult:
    """Run local-only OCR/text extraction and return normalized structured fields.

    Raw text is discarded in memory after parsing and never logged or persisted.
    """
    if not is_ocr_supported(category):
        return ExtractionResult(
            status="NOT_APPLICABLE",
            engine="none",
            overall_confidence=0.0,
            fields=[],
            warnings=["This document category (e.g., photo or signature) does not require OCR text extraction."],
        )

    provider: OcrProvider = PdfTextProvider() if content_type == "application/pdf" else TesseractOcrProvider()
    ocr_res = provider.extract_text(content, content_type)
    logger.info(
        "local_ocr_completed",
        extra={
            "extra_fields": {
                "category": category,
                "engine": ocr_res.engine,
                "confidence": ocr_res.confidence,
                "text_length": len(ocr_res.text),
            }
        },
    )

    if not ocr_res.text.strip():
        return ExtractionResult(
            status="FAILED",
            engine=ocr_res.engine,
            overall_confidence=0.0,
            fields=[],
            warnings=ocr_res.warnings or ["No text extracted."],
        )

    candidates = extract_structured_fields(
        ocr_res.text,
        category=category,
        base_confidence=max(0.45, ocr_res.confidence),
    )
    warnings = list(ocr_res.warnings)
    if not candidates:
        warnings.append("Text was read, but no structured scheme fields matched. You can add/confirm fields manually.")
    elif any(f.needs_review for f in candidates):
        warnings.append("Some fields are low-confidence or sensitive and require your confirmation before reuse.")

    overall = (
        round(sum(f.confidence for f in candidates) / len(candidates), 2)
        if candidates
        else round(ocr_res.confidence, 2)
    )
    return ExtractionResult(
        status="PENDING_REVIEW",
        engine=ocr_res.engine,
        overall_confidence=overall,
        fields=candidates,
        warnings=warnings,
    )
