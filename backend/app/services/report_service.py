"""Conservative text and laboratory-result extraction for medical documents.

Values and ranges in this module are copied from the source document. It does
not supply population reference intervals or diagnose medical conditions.
"""

from decimal import Decimal, InvalidOperation
from io import BytesIO
import re

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader


MAX_OCR_PAGES = 20
OCR_IMAGE_SCALE = 2
_NUMBER = r"[<>≤≥]?\s*-?\d+(?:[.,]\d+)?"
_RESULT_LINE = re.compile(
    rf"^\s*(?P<name>[A-Za-z][A-Za-z0-9 ()/.,+'_-]{{1,60}}?)\s{{1,}}"
    rf"(?P<value>{_NUMBER})\s*(?P<unit>[A-Za-z0-9%µμ][A-Za-z0-9%µμ/^.*_-]*)?"
    rf"(?:\s+(?:ref(?:erence)?(?:\s+range)?\s*:?\s*)?"
    rf"(?P<low>-?\d+(?:[.,]\d+)?)\s*(?:-|–|—|to)\s*"
    rf"(?P<high>-?\d+(?:[.,]\d+)?)(?:\s*[A-Za-z%µμ][A-Za-z0-9%µμ/^.*_-]*)?)?"
    rf"(?:\s+(?P<flag>H|L|HIGH|LOW|ABNORMAL|NORMAL))?\s*$",
    re.IGNORECASE,
)
_PAGE_MARKER = re.compile(r"^---\s*page\s+\d+\s*---$", re.IGNORECASE)


def _ocr_image(image: Image.Image) -> str:
    try:
        import pytesseract
    except ImportError as exc:
        raise ValueError("OCR is unavailable: install pytesseract and the Tesseract OCR binary.") from exc

    try:
        prepared = ImageOps.grayscale(image)
        return pytesseract.image_to_string(prepared, timeout=20).strip()
    except Exception as exc:
        # Do not leak file paths, OCR input, or patient data in logs/API errors.
        raise ValueError("This PDF may be scanned or contain no selectable text. OCR could not read this document. Upload a clearer file or enter its results manually.") from exc


def _ocr_pdf(content: bytes) -> str:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise ValueError("OCR is unavailable for scanned PDFs: install pypdfium2, pytesseract, and Tesseract.") from exc

    try:
        document = pdfium.PdfDocument(content)
        if len(document) > MAX_OCR_PAGES:
            raise ValueError(f"Scanned PDFs are limited to {MAX_OCR_PAGES} pages for OCR.")
        text = []
        for index in range(len(document)):
            page = document[index]
            bitmap = page.render(scale=OCR_IMAGE_SCALE)
            text.append(f"--- Page {index + 1} ---\n{_ocr_image(bitmap.to_pil())}")
        return "\n".join(part for part in text if part).strip()
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("The scanned PDF could not be rendered for OCR.") from exc


def extract_pdf_text(content: bytes) -> str:
    if not content:
        raise ValueError("The PDF file is empty.")
    if b"%PDF-" not in content[:1024]:
        raise ValueError("The uploaded file is not a valid PDF.")
    try:
        reader = PdfReader(BytesIO(content), strict=True)
    except Exception as exc:
        raise ValueError("The uploaded PDF is invalid or corrupted.") from exc
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported.")
    if not reader.pages:
        raise ValueError("The PDF contains no pages.")
    try:
        page_text = [page.extract_text() or "" for page in reader.pages]
        extracted = "\n".join(
            f"--- Page {index + 1} ---\n{text}" for index, text in enumerate(page_text)
        ).strip()
    except Exception as exc:
        raise ValueError("Unable to extract text from the PDF.") from exc
    if any(text.strip() for text in page_text):
        return extracted

    extracted = _ocr_pdf(content)
    if not extracted:
        raise ValueError("OCR found no readable text. Upload a clearer document or enter its results manually.")
    return extracted


def extract_image_text(content: bytes) -> str:
    if not content:
        raise ValueError("The report image is empty.")
    try:
        image = Image.open(BytesIO(content))
        image.verify()
        image = Image.open(BytesIO(content))
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("The uploaded report image is invalid or corrupted.") from exc
    extracted = _ocr_image(image)
    if not extracted:
        raise ValueError("OCR found no readable text. Upload a clearer image or enter its results manually.")
    return extracted


def extract_report_text(content: bytes, content_type: str) -> str:
    if content_type == "application/pdf":
        return extract_pdf_text(content)
    if content_type in {"image/png", "image/jpeg"}:
        return extract_image_text(content)
    if content_type == "text/plain":
        try:
            text = content.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise ValueError("TXT reports must be UTF-8 encoded.") from exc
        if not text:
            raise ValueError("The uploaded report contains no readable text.")
        return text
    raise ValueError("Unsupported report file type.")


def _decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value.replace(",", ".").replace(" ", ""))
    except (InvalidOperation, AttributeError):
        return None


def extract_lab_values(text: str) -> dict:
    """Parse simple tabular rows and retain their exact source line/value.

    Rows that do not match an unambiguous value pattern are surfaced as
    unparsed measurement lines for clinician review instead of guessed.
    """
    parsed = []
    unparsed = []
    for source_line in (line.strip() for line in text.splitlines() if line.strip()):
        if re.match(r"^ref(?:erence)?(?:\s+range)?\b", source_line, re.IGNORECASE):
            continue
        if _PAGE_MARKER.match(source_line):
            continue
        match = _RESULT_LINE.match(source_line)
        if not match or not any(char.isdigit() for char in source_line):
            continue
        groups = match.groupdict()
        reference_range = None
        if groups["low"] is not None and groups["high"] is not None:
            reference_range = f"{groups['low']} - {groups['high']}"

        flag = (groups["flag"] or "").upper()
        interpretation = "unknown"
        value_decimal = _decimal(groups["value"])
        low_decimal = _decimal(groups["low"]) if groups["low"] else None
        high_decimal = _decimal(groups["high"]) if groups["high"] else None
        if flag in {"H", "HIGH"}:
            interpretation = "high"
        elif flag in {"L", "LOW"}:
            interpretation = "low"
        elif flag == "NORMAL":
            interpretation = "within_reported_range"
        elif value_decimal is not None and low_decimal is not None and high_decimal is not None:
            if value_decimal < low_decimal:
                interpretation = "low"
            elif value_decimal > high_decimal:
                interpretation = "high"
            else:
                interpretation = "within_reported_range"

        parsed.append({
            "test_name": groups["name"].strip(),
            "value": groups["value"].strip(),
            "unit": groups["unit"],
            "reference_range": reference_range,
            "interpretation": interpretation,
            "source_line": source_line,
            "uncertainty": None if reference_range or flag else "No reference range or explicit flag was present on this row.",
        })

    for source_line in (line.strip() for line in text.splitlines() if line.strip()):
        if any(char.isdigit() for char in source_line) and not any(
            value["source_line"] == source_line for value in parsed
        ):
            unparsed.append(source_line)
    return {
        "results": parsed,
        "unparsed_measurement_lines": unparsed[:100],
        "missing_information": ["Patient-specific context and clinician interpretation are not inferred from the report."],
        "clinical_note": "Values, units, and ranges are transcribed from the document; no reference interval is supplied by MAHIP.",
    }


def basic_report_findings(text: str) -> dict:
    """Expose only evidence present in extracted text; never diagnose."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    abnormal_keywords = ["high", "low", "elevated", "decreased", "abnormal", "positive", "critical", "below", "above"]
    flagged = [line for line in lines if any(keyword in line.lower() for keyword in abnormal_keywords)]
    lab_values = extract_lab_values(text)
    return {
        "line_count": len(lines),
        "flagged_lines": flagged[:50],
        "laboratory_values": lab_values["results"],
        "unparsed_measurement_lines": lab_values["unparsed_measurement_lines"],
        "laboratory_observations": [line for line in lines if any(char.isdigit() for char in line)][:100],
        "reference_range_lines": [line for line in lines if "reference" in line.lower() or "ref range" in line.lower()][:100],
        "text_preview": text[:4000],
    }
