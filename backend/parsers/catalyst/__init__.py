"""
Pulls the info out of a Catalyst work order PDF.

There are two ways a work order can show up, and both give back the same thing:

1. The normal emailed PDF. It has real text in it, so text.py reads it straight out. No OCR.
2. A scan, which is just a picture of the page. scan.py straightens it and OCRs it.

parse(path) figures out which one it is and gives back:
    {
      "source":    "text" or "ocr",
      "fields":    {label: value},
      "contacts":  [{column: value}],   one per person on the lease
      "ambiguous": [[label, label]],    two labels that shared a cell, so the split was a guess
      "warnings":  [str],               anything else I should look at by hand
    }
"""
import re

import pdfplumber

from .common import GREY, color


def detect(path):
    """Quick look at whether a PDF could be Catalyst's, before doing any real work.
    "text" means it's one of their emailed ones. "scan" means it's a scan, and the only
    way to know if it's theirs is to try. None means it's someone else's."""
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        words = page.extract_words()
        text = " ".join(w["text"] for w in words)
        has_cells = any(color(r) == GREY for r in page.rects)
    if len(words) < 5:
        return "scan"
    if "Work Order Detail" in text:
        return "text" if has_cells else "scan"    # no grey boxes means a scanner stuck its own OCR text on it
    return None


def looks_right(result):
    """True if what came back is really a Catalyst work order. A scan from somebody else
    can have a dark bar in about the right spot, and then the template reads junk out
    of the wrong places."""
    f = result["fields"]
    return bool(re.fullmatch(r"\d{3,8}", f.get("W.O. #", "").strip())) and any(c.isdigit() for c in f.get("Location", ""))


def parse(path):
    """Uses the PDF's own text if it has it, otherwise OCRs it."""
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        n_pages = len(pdf.pages)
        # The emailed ones have text AND the grey label boxes
        has_text = len(page.extract_words()) >= 5
        has_cells = any(color(r) == GREY for r in page.rects)
        if has_text and has_cells:
            from .text import parse_text
            result = parse_text(page)
    if not (has_text and has_cells):
        # No text means it's a scan. Text but no grey boxes is a scan too, some scanners
        # run their own OCR and stick text on it, but text.py can't use that without the boxes.
        # scan.py gets imported down here so you don't need Tesseract installed
        # if you only ever use the emailed ones
        from .scan import parse_scan
        result = parse_scan(path)

    if n_pages > 1:
        result["warnings"].append(f"PDF has {n_pages} pages; only page 1 was read")
    return result
