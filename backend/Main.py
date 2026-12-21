"""Runs every PDF in backend/pdfs/ through the parser and prints what it got.

    python3 Main.py                  reads each PDF the normal way, same as an upload
    python3 Main.py some.pdf ...     just those PDFs (tests/fixtures/*.pdf works too)
    python3 Main.py --ocr            makes every PDF go through Catalyst's scan reader,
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

    picked = [Path(a) for a in sys.argv[1:] if not a.startswith("--")]
    for pdf in picked or sorted(PDF_FOLDER.glob("*.pdf")):
        print("=" * 60)
        print(f"File:   {pdf.name}")
        try:
            result = parse_scan(pdf) if force_ocr else parse_work_order(pdf)
        except Exception as e:
            # One bad PDF shouldn't stop the rest
            print(f"Method: couldn't read it ({e})")
            continue
        if force_ocr:
            method = "OCR, forced with --ocr"
        else:
            method = f'{result["method"]} reader, {METHODS.get(result["source"], result["source"])}'

        print(f"Method: {method}")
        print("=" * 60)
        print(json.dumps(result, indent=2))
        print()


if __name__ == "__main__":
    main()
