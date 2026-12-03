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
_NUMBER_TOKEN = r"[<>≤≥]?-?\d[\d,]*(?:[.]\d+)?"
_REFERENCE_RANGE = re.compile(
    rf"(?:reference\s+(?:interval|range)|ref(?:erence)?\s+range)\s*:?\s*"
    rf"(?P<low>{_NUMBER_TOKEN})\s*(?:-|–|—|to|�)\s*"
    rf"(?P<high>{_NUMBER_TOKEN})",
    re.IGNORECASE,
)
_FLAG = re.compile(r"(?:flag|status)\s*:?\s*(?P<flag>H|L|HIGH|LOW|ABNORMAL|NORMAL)\b", re.IGNORECASE)
_PAGE_MARKER = re.compile(r"^(?:---\s*)?page\s+\d+(?:\s*---)?$", re.IGNORECASE)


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
        normalized = value.replace(" ", "")
        if "," in normalized and "." in normalized:
            normalized = normalized.replace(",", "")
        elif "," in normalized:
            whole, fraction = normalized.rsplit(",", 1)
            normalized = (
                whole.replace(",", "") + fraction
                if len(fraction) == 3 and whole.replace(",", "").isdigit()
                else whole.replace(",", "") + "." + fraction
            )
        return Decimal(normalized)
    except (InvalidOperation, AttributeError):
        return None


def extract_lab_values(text: str) -> dict:
    """Parse row-wise and column-wise lab tables without inventing values."""
    parsed = []
    unparsed = []
    column_line_indexes = set()
    source_lines = []
    page_number = None
    for raw_line in text.splitlines():
        source_line = raw_line.strip()
        if not source_line:
            continue
        page_match = re.match(r"^(?:---\s*)?page\s+(\d+)(?:\s*---)?$", source_line, re.IGNORECASE)
        if page_match:
            page_number = int(page_match.group(1))
        source_lines.append((source_line, page_number))

    # pypdf can expose bordered tables as vertical columns. Reconstruct only
    # complete Test/Result/Unit/Reference interval groups, with an optional
    # Flag column. A malformed group is retained as one unparsed row.
    for index, (header, table_page) in enumerate(source_lines):
        if header.casefold() != "test":
            continue
        column_headers = [line.casefold() for line, _page in source_lines[index:index + 5]]
        if column_headers[:5] == ["test", "result", "unit", "reference interval", "flag"]:
            column_width = 5
        elif column_headers[:4] == ["test", "result", "unit", "reference interval"]:
            column_width = 4
        else:
            continue
        cursor = index + column_width
        while cursor + column_width - 1 < len(source_lines):
            test_name, test_page = source_lines[cursor]
            value, value_page = source_lines[cursor + 1]
            unit, unit_page = source_lines[cursor + 2]
            reference, reference_page = source_lines[cursor + 3]
            flag, flag_page = source_lines[cursor + 4] if column_width == 5 else ("", None)
            if not re.match(r"^[A-Za-z][A-Za-z0-9 ()/.,+'_-]{0,60}$", test_name):
                break
            if not re.fullmatch(_NUMBER_TOKEN, value):
                break
            reference_match = re.fullmatch(
                rf"(?P<low>{_NUMBER_TOKEN})\s*(?:-|–|—|to|�)\s*(?P<high>{_NUMBER_TOKEN})",
                reference,
            )
            if not reference_match:
                unparsed.append({
                    "source_line": " | ".join((test_name, value, unit, reference, flag)).strip(" |"),
                    "page": next((page for page in (test_page, value_page, unit_page, reference_page) if page is not None), None),
                })
                column_line_indexes.update(range(cursor, cursor + column_width))
                cursor += column_width
                continue
            if flag.upper() not in {"", "H", "L", "HIGH", "LOW", "ABNORMAL", "NORMAL", "�", "-", "–", "—"}:
                break
            low = reference_match.group("low")
            high = reference_match.group("high")
            normalized_flag = "" if flag in {"�", "-", "–", "—"} else flag.upper()
            value_decimal = _decimal(value)
            low_decimal = _decimal(low)
            high_decimal = _decimal(high)
            interpretation = "unknown"
            if normalized_flag in {"H", "HIGH"}:
                interpretation = "high"
            elif normalized_flag in {"L", "LOW"}:
                interpretation = "low"
            elif normalized_flag == "NORMAL":
                interpretation = "within_reported_range"
            elif value_decimal is not None and low_decimal is not None and high_decimal is not None:
                interpretation = "within_reported_range" if low_decimal <= value_decimal <= high_decimal else ("low" if value_decimal < low_decimal else "high")
            parsed.append({
                "test_name": test_name,
                "value": value,
                "unit": unit or None,
                "reference_range": f"{low} - {high}",
                "interpretation": interpretation,
                "source_line": " | ".join((test_name, value, unit, reference, flag)),
                "source_lines": [test_name, value, unit, reference, flag],
                "page": next((page for page in (test_page, value_page, unit_page, reference_page, flag_page, table_page) if page is not None), None),
                "uncertainty": None if normalized_flag or reference else "No reference range or explicit flag was present on this row.",
            })
            column_line_indexes.update(range(cursor, cursor + column_width))
            cursor += column_width

    for line_index, (source_line, page_number) in enumerate(source_lines):
        if _PAGE_MARKER.match(source_line):
            continue
        if line_index in column_line_indexes:
            continue
        if re.match(
            r"^(?:patient\b|report\s+id\b|collection\s+date\b|report\s+date\b|"
            r"age\b|ordering\s+clinician\b|specimen\b|status\b|important:\b|end\s+of\s+)",
            source_line,
            re.IGNORECASE,
        ):
            continue
        if not any(char.isdigit() for char in source_line):
            continue

        value_match = next(
            (
                candidate
                for candidate in re.finditer(_NUMBER_TOKEN, source_line)
                if (
                    source_line[:candidate.start()].rstrip().endswith(":")
                    or (
                        candidate.start() > 0
                        and source_line[candidate.start() - 1].isspace()
                    )
                )
                and not re.match(r"-\s*[A-Za-z]", source_line[candidate.end():])
            ),
            None,
        )
        if not value_match:
            continue
        raw_name_part = source_line[:value_match.start()]
        # Metadata such as SYN-1001 and report dates must not become lab rows.
        if not raw_name_part or not (
            raw_name_part.rstrip().endswith(":")
            or raw_name_part[-1].isspace()
        ):
            continue
        name = raw_name_part.rstrip(': ').strip()
        if not name or not name[0].isalpha():
            continue

        value = value_match.group(0).strip()
        remainder = source_line[value_match.end():]
        range_match = _REFERENCE_RANGE.search(remainder)
        flag_match = _FLAG.search(remainder)
        reference_range = None
        low = high = None
        if range_match:
            low = range_match.group("low").strip()
            high = range_match.group("high").strip()
            reference_range = f"{low} - {high}"
        else:
            inline_range = re.search(
                rf"(?P<low>{_NUMBER_TOKEN})\s*(?:-|–|—|to|�)\s*(?P<high>{_NUMBER_TOKEN})",
                remainder,
                re.IGNORECASE,
            )
            if inline_range:
                range_match = inline_range
                low = inline_range.group("low").strip()
                high = inline_range.group("high").strip()
                reference_range = f"{low} - {high}"

        unit_end = len(remainder)
        for match_end in (range_match.start() if range_match else None, flag_match.start() if flag_match else None):
            if match_end is not None:
                unit_end = min(unit_end, match_end)
        unit = remainder[:unit_end].strip(" \t:,-") or None
        flag = (flag_match.group("flag") if flag_match else "").upper()
        interpretation = "unknown"
        value_decimal = _decimal(value)
        low_decimal = _decimal(low) if low else None
        high_decimal = _decimal(high) if high else None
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
            "test_name": name,
            "value": value,
            "unit": unit,
            "reference_range": reference_range,
            "interpretation": interpretation,
            "source_line": source_line,
            "page": page_number,
            "uncertainty": None if reference_range or flag else "No reference range or explicit flag was present on this row.",
        })

    parsed_source_lines = {value["source_line"] for value in parsed}
    for line_index, (source_line, page_number) in enumerate(source_lines):
        if line_index in column_line_indexes:
            continue
        if (
            _PAGE_MARKER.match(source_line)
            or re.match(
                r"^(?:patient\b|patient\s+name|patient\s+id|age(?:\s*/\s*gender|\s+\d+\s+years?\s*/)|\d+\s+years?\s*/\s*|report\s+id|"
                r"collection\s+date|report\s+date|ordering\s+clinician|specimen|status|important:|end\s+of\s+)",
                source_line,
                re.IGNORECASE,
            )
            or re.fullmatch(r"[A-Z]{2,}(?:-[A-Z0-9]+)+", source_line)
            or re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", source_line)
        ):
            continue
        if any(char.isdigit() for char in source_line) and source_line not in parsed_source_lines:
            unparsed.append({"source_line": source_line, "page": page_number})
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
