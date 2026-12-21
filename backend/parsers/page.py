"""
Gets the words off page 1 of any PDF, and where each one sits on the page.

If the PDF has real text in it (an emailed one) the words come straight out of it.
If it's a scan, ocr.py straightens it and OCRs it. Either way every word is
{text, x0, x1, top, bottom} in points with 0 at the top of the page, so nothing after
this has to care how it got read.

The words then get put back together into lines, and each line gets cut into segments
wherever there's a big gap. A segment is usually one "Label: value" or one cell of a table.
"""
import statistics

import pdfplumber

MIN_TEXT_WORDS = 20    # fewer than this and it's a scan (or a scanner's own junk OCR layer)


def load(path):
    """Gives back {words, lines, source, n_pages, width, height}. source is "text" or "ocr"."""
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[0]
        n_pages, width, height = len(pdf.pages), page.width, page.height
        words = [{k: w[k] for k in ("text", "x0", "x1", "top", "bottom")} for w in page.extract_words()]
    source = "text"
    if len(words) < MIN_TEXT_WORDS:
        from .ocr import ocr_words      # down here so text PDFs don't need Tesseract
        words, width, height = ocr_words(path)
        source = "ocr"
    return {"words": words, "lines": lines(words), "source": source,
            "n_pages": n_pages, "width": width, "height": height}


def _segment(words):
    return {"text": " ".join(w["text"] for w in words), "x0": words[0]["x0"], "x1": words[-1]["x1"],
            "top": min(w["top"] for w in words), "bottom": max(w["bottom"] for w in words)}


def lines(words):
    """Words into lines top to bottom, each line cut into segments at big gaps.
    A gap counts as big when it's wider than about 3 spaces for that size of text."""
    out = []
    for w in sorted(words, key=lambda w: ((w["top"] + w["bottom"]) / 2, w["x0"])):
        mid, h = (w["top"] + w["bottom"]) / 2, w["bottom"] - w["top"]
        if out and abs(mid - out[-1]["mid"]) < max(2.5, 0.45 * h):
            out[-1]["words"].append(w)
        else:
            out.append({"mid": mid, "words": [w]})
    result = []
    for L in out:
        ws = sorted(L["words"], key=lambda w: w["x0"])
        h = statistics.median(w["bottom"] - w["top"] for w in ws)
        gap = max(8.0, 0.9 * h)
        segs, cur = [], [ws[0]]
        for prev, w in zip(ws, ws[1:]):
            if w["x0"] - prev["x1"] > gap:
                segs.append(_segment(cur))
                cur = []
            cur.append(w)
        segs.append(_segment(cur))
        result.append({"top": min(s["top"] for s in segs), "bottom": max(s["bottom"] for s in segs),
                       "height": h, "x0": segs[0]["x0"], "segments": segs,
                       "text": " ".join(s["text"] for s in segs)})
    return result


def layout_text(page):
    """The page as plain text for the model, one line per line with a few spaces between
    segments so it can still tell the columns apart."""
    return "\n".join("   ".join(s["text"] for s in L["segments"]) for L in page["lines"])
