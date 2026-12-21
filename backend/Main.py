"""Runs every PDF in backend/pdfs/ through the parser and prints what it got.

    python3 backend/Main.py          reads each PDF the normal way
    python3 backend/Main.py --ocr    makes every PDF go through the scan reader,
                                     even if it has text, to see how the OCR does
"""
import json
import sys
from pathlib import Path

from parsers import parse_work_order

# Next to this file, so it works no matter whose computer it's on
PDF_FOLDER = Path(__file__).parent / "pdfs"

# What to print for each method so it's obvious which one ran
METHODS = {
    "text": "text",
    "ocr": "OCR",
}


def main():
    force_ocr = "--ocr" in sys.argv
    if force_ocr:
        from parsers.catalyst.scan import parse_scan

    for pdf in sorted(PDF_FOLDER.glob("*.pdf")):
        print("=" * 60)
        print(f"File:   {pdf.name}")
        try:
            result = parse_scan(pdf) if force_ocr else parse_work_order(pdf)
        except Exception as e:
            # One bad PDF shouldn't stop the rest
            print(f"Method: couldn't read it ({e})")
            continue
        method = METHODS.get(result["source"], result["source"])
        if force_ocr:
            method += ", forced with --ocr"
        print(f"Method: {method}")
        print("=" * 60)
        print(json.dumps(result, indent=2))
        print()


if __name__ == "__main__":
    main()
