
from pathlib import Path
from pprint import pprint

from app.services.report_service import (
    extract_pdf_text,
    extract_lab_values,
)

pdf_path = Path(r"C:\Users\sandr\Downloads\01_CBC_one-result-per-line.pdf")

if not pdf_path.exists():
    raise FileNotFoundError(
        f"PDF not found: {pdf_path.resolve()}"
    )

pdf_bytes = pdf_path.read_bytes()

print("\n========== PDF FILE ==========")
print("File:", pdf_path.resolve())
print("Size:", len(pdf_bytes), "bytes")

print("\n========== EXTRACTED TEXT ==========")

text = extract_pdf_text(pdf_bytes)

print("Extracted characters:", len(text))
print(text if text else "NO TEXT EXTRACTED")

print("\n========== PARSED LAB VALUES ==========")

result = extract_lab_values(text)
pprint(result)

print("\n========== SUMMARY ==========")
print("PDF text extracted:", bool(text.strip()))
print("Laboratory values found:", len(result.get("results", [])))
print("Unparsed measurement lines:",
      len(result.get("unparsed_measurement_lines", [])))
