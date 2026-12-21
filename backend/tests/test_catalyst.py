"""
Checks the OCR against the text version of the same work order.

The text version is always right, so it's the answer key:
  - A PDF with text in it gets run both ways and the two have to match.
  - A real scan gets matched up with the text PDF that has the same W.O. #, and the
    OCR has to match that. So if I scan a work order I already have the email for,
    putting both in pdfs/ makes the scan part of the test.
  - A scan with no text copy can't be checked, so it just gets skipped.

If Catalyst changes their form, this is what should catch it.

The PDFs have tenant info in them and are gitignored, so this only runs on my machine.

    cd backend
    python -m pytest tests          # or without pytest: python -m tests.test_catalyst
"""
import re
from difflib import SequenceMatcher
from pathlib import Path

import pdfplumber

from parsers.catalyst.common import GREY, color
from parsers.catalyst.scan import parse_scan
from parsers.catalyst.text import parse_text

PDFS = sorted((Path(__file__).parent.parent / "pdfs").glob("*.pdf"))
MIN_MATCH = 0.9   # OCR gets close but not perfect ("GFCIs" comes out "GFCls"), so 90% the same is a pass


def _text_result(pdf):
    """The text reader's answer for a PDF, or None if it's a scan with no text to read.
    Same check as parse() uses to pick."""
    with pdfplumber.open(pdf) as doc:
        page = doc.pages[0]
        if len(page.extract_words()) >= 5 and any(color(r) == GREY for r in page.rects):
            return parse_text(page)
    return None


def _norm(s):
    """Takes out all the spaces. OCR gets the letters right a lot more often than the
    spacing ("944N 700EApt4" for "944 N 700 E Apt 4"), and the spacing doesn't matter."""
    return re.sub(r"\s+", "", s)


def _similar(a, b):
    """True if two values are the same or close enough."""
    a, b = _norm(a), _norm(b)
    return a == b or SequenceMatcher(None, a, b).ratio() >= MIN_MATCH


def _diff(key, scan):
    """Everything in the OCR result that doesn't match the answer key."""
    problems = []
    if set(key["fields"]) != set(scan["fields"]):
        problems.append(f"field names differ: {set(key['fields']) ^ set(scan['fields'])}")
    for k, v in key["fields"].items():
        if k in scan["fields"] and not _similar(v, scan["fields"][k]):
            problems.append(f"{k}: {v!r} vs {scan['fields'][k]!r}")
    if len(key["contacts"]) != len(scan["contacts"]):
        problems.append(f"contacts: {len(key['contacts'])} rows vs {len(scan['contacts'])}")
    for k_row, s_row in zip(key["contacts"], scan["contacts"]):
        for k, v in k_row.items():
            if not _similar(v, s_row.get(k, "")):
                problems.append(f"contacts {k}: {v!r} vs {s_row.get(k)!r}")
    problems += [f"warning: {w}" for w in scan["warnings"]]
    return problems


def check_all():
    """Runs every PDF through the OCR and checks it against its answer key.
    Gives back {file name: list of problems}, or None for a scan with nothing to check against."""
    text_results = {pdf: _text_result(pdf) for pdf in PDFS}
    # Answer keys by W.O. #, from every PDF that has text
    keys = {r["fields"].get("W.O. #", "").strip(): r for r in text_results.values() if r}

    results = {}
    for pdf in PDFS:
        try:
            scan = parse_scan(pdf)
        except ValueError as e:
            # Not a Catalyst form at all (the lease that's in pdfs/), so there's nothing to check.
            # If it's one with a text copy though, the scan reader should have read it
            results[pdf.name] = [f"scan reader couldn't read it: {e}"] if text_results[pdf] else None
            continue
        key = text_results[pdf] or keys.get(scan["fields"].get("W.O. #", "").strip())
        results[pdf.name] = _diff(key, scan) if key else None
    return results


def test_scan_matches_text():
    """What pytest runs. Fails if any PDF has problems."""
    assert PDFS, "no PDFs in backend/pdfs/"
    failures = {name: p for name, p in check_all().items() if p}
    assert not failures, failures


if __name__ == "__main__":
    # So it can run without pytest installed
    for name, problems in check_all().items():
        if problems is None:
            print(f"{name}: skipped, it's not a Catalyst form or there's no text copy with the same W.O. # to check it against")
            continue
        print(f"{name}: {'OK' if not problems else ''}")
        for line in problems:
            print("   ", line)
