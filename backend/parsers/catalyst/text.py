"""
Reads a normal Catalyst work order, the kind that comes in by email.

These PDFs have real text in them, and every cell in the table is drawn as a colored box:
    grey  (0.8, 0.8, 0.8) = a label, like "Priority"
    white (1, 1, 1)       = the value that goes with it
So for every grey box, the value is whatever's written in the white box right next to it.
No OCR needed, the text comes straight out of the PDF.
"""
from .common import GREY, WHITE, color, split_shared_cell

TOL = 1.5        # how close two edges have to be (in points) to count as lined up
LINE_GAP = 4     # label lines closer than this are one label that wrapped ("Scheduled End" / "Date")


def _inside(word, rect):
    """True if the middle of the word is inside the box. That's how a word gets matched to a cell."""
    cx, cy = (word["x0"] + word["x1"]) / 2, (word["top"] + word["bottom"]) / 2
    return rect["x0"] <= cx <= rect["x1"] and rect["top"] <= cy <= rect["bottom"]


def _lines(words):
    """Puts words back together into lines of text, top to bottom.
    pdfplumber gives back separate words, so anything at the same height is one line."""
    lines = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(w["top"] - lines[-1]["top"]) < 2:
            lines[-1]["words"].append(w)
            lines[-1]["bottom"] = max(lines[-1]["bottom"], w["bottom"])
        else:
            lines.append({"top": w["top"], "bottom": w["bottom"], "words": [w]})
    for L in lines:
        L["words"].sort(key=lambda w: w["x0"])
        L["text"] = " ".join(w["text"] for w in L["words"])
    return lines


def _blocks(lines, gap):
    """Joins lines that are really close together, so a label that wrapped onto two lines
    turns back into one. Lines farther apart than gap stay separate, which is how a cell
    with two labels in it ends up as two."""
    out = []
    for L in lines:
        if out and L["top"] - out[-1]["bottom"] < gap:
            out[-1]["lines"].append(L["text"])
            out[-1]["bottom"] = L["bottom"]
        else:
            out.append({"top": L["top"], "bottom": L["bottom"], "lines": [L["text"]]})
    return [" ".join(b["lines"]) for b in out]


def _dedupe(rects):
    """The PDF draws a lot of cells twice, so get rid of the copies."""
    seen, out = set(), []
    for r in rects:
        k = tuple(round(r[a]) for a in ("x0", "top", "x1", "bottom"))
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def _same_row(a, b):
    """True if two cells have the same top and bottom, so they're on the same row."""
    return abs(a["top"] - b["top"]) < TOL and abs(a["bottom"] - b["bottom"]) < TOL


def _text_in(words, rect):
    """The lines of text inside a cell. Empty list if there's no cell."""
    return [L["text"] for L in _lines([w for w in words if _inside(w, rect)])] if rect else []


def _fields(words, label_cells, white):
    """Goes through every grey label cell and grabs the text from the white cell next to it.
    The Description box gets picked up here too since it's just another grey and white pair."""
    fields, ambiguous = {}, []
    for g in sorted(label_cells, key=lambda r: (r["top"], r["x0"])):
        labels = _blocks(_lines([w for w in words if _inside(w, g)]), LINE_GAP)
        if not labels:
            continue
        # The value cell is the white one on the same row that starts right where the grey one ends
        vcell = next((v for v in white if _same_row(v, g) and abs(v["x0"] - g["x1"]) < TOL), None)
        values = _text_in(words, vcell)
        if len(labels) == 1:
            fields[labels[0]] = "\n".join(values)
        else:
            # One cell with two labels in it ("Scheduled End Date" and "Key Code").
            # The split is a guess so it goes in ambiguous to get double checked
            fields.update(split_shared_cell(values, labels))
            if values:
                ambiguous.append(labels)
    return fields, ambiguous


def _contacts(words, header_cells, white):
    """Reads the "Contacts Named On Lease" table. The header cells give the column names,
    and the white cells lined up under them are the rows."""
    cols = sorted(header_cells, key=lambda r: r["x0"])
    names = [" ".join(_text_in(words, c)) for c in cols]
    # Only the white cells that are below the header and line up with one of its columns
    body = [v for v in white if v["top"] >= cols[0]["bottom"] - TOL
            and any(abs(v["x0"] - c["x0"]) < TOL and abs(v["x1"] - c["x1"]) < TOL for c in cols)]
    table = []
    for top in sorted({round(v["top"], 1) for v in body}):    # each different top is a new row
        row = {}
        for name, c in zip(names, cols):
            cell = next((v for v in body if abs(v["top"] - top) < TOL and abs(v["x0"] - c["x0"]) < TOL), None)
            row[name] = " ".join(_text_in(words, cell))
        if any(row.values()):        # skip blank rows, 20039 has a header and nothing under it
            table.append(row)
    return table


def parse_text(page):
    """Reads everything off an emailed work order. Takes a pdfplumber page, not a file path."""
    words = page.extract_words()
    grey = _dedupe([r for r in page.rects if color(r) == GREY])
    white = _dedupe([r for r in page.rects if color(r) == WHITE])

    # The contacts table header is the only row with 3 or more grey cells next to each other.
    # Everything else grey is a normal label
    header_cells = [g for g in grey if sum(_same_row(g, o) for o in grey) >= 3]
    label_cells = [g for g in grey if g not in header_cells]

    fields, ambiguous = _fields(words, label_cells, white)
    contacts = _contacts(words, header_cells, white) if header_cells else []
    return {"source": "text", "fields": fields, "contacts": contacts,
            "ambiguous": ambiguous, "warnings": []}
