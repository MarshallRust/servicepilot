"""
Reads a scanned Catalyst work order, where the PDF is just a picture of the page.

There's no text or cell boxes to go off of, only pixels. The columns and labels of the
top grid are the same on every Catalyst work order, so I measured them once (the
TEMPLATE numbers below) and line them up with the black "Work Order Detail" bar on
each scan. The row heights change depending on what's in them though, so the rows get
found from where the text is (see _top_grid). Then each cell gets OCR'd by itself.

The contacts table and the Description box change size too, so those get found on the
page instead of coming from the template.

Positions are in PDF points (72 per inch) unless the name has px in it.
"""
import re

import numpy as np
from pdf2image import convert_from_path
from PIL import Image, ImageOps
from pytesseract import pytesseract

from .common import CONTACT_COLUMNS, split_shared_cell

OCR_DPI = 300
SCALE = 72 / OCR_DPI     # multiply by this to go from pixels to points

# Catalyst's form layout, measured off 20039 and 20053.
# If Catalyst ever changes their form, these are the numbers that need redoing.
# TEMPLATE_ROWS only gets used as a backup now, the real row heights change with what's
# in them (Managed By is shorter on the Maintenance PDF since Joe's email fits on one line)
TEMPLATE_BAR = (72, 104, 489, 115)          # "Work Order Detail" bar: left, top, right, bottom
TEMPLATE_ROWS = [115, 138, 215, 241, 293, 318, 341, 389]   # the line above each row, plus the bottom
TEMPLATE_VALUE_COLS = [(138, 294), (381, 489)]   # left and right edge of the two white value columns
TEMPLATE_LABELS = [
    ("W.O. #", "Request By"),
    ("Location", "Work Phone"),
    ("Date Created", "Mobile Phone"),
    ("Managed By", "Home Phone"),
    ("Priority", "Authorization to Enter"),
    ("Status", "Start Date"),
    ("Age", ("Scheduled End Date", "Key Code")),   # these two share one cell
]
# Anything dark that's narrower than this isn't one of the header bars (a logo or something)
MIN_BAR_WIDTH = 0.8 * (TEMPLATE_BAR[2] - TEMPLATE_BAR[0])


def _px(pt):
    """Points to pixels."""
    return int(pt / SCALE)


def _runs(mask, min_len):
    """Finds the stretches of True in a list and returns (start, end) for each one.
    Stretches shorter than min_len get thrown out. Most of the finding-things-on-the-page
    code is just this, run on rows or columns of dark or grey pixels."""
    runs, start = [], None
    for i, v in enumerate(list(mask) + [False]):   # the extra False closes a run that goes to the end
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= min_len:
                runs.append((start, i))
            start = None
    return runs


# ---------- Finding the black bars and straightening the page ----------

def _dark_bars(lum):
    """Finds the solid black header bars ("Work Order Detail" and "Description of Work").
    Only looks at brightness, so it doesn't matter if it was scanned in color or not."""
    dark = lum < 110
    rows = dark.mean(axis=1) > 0.4                 # a line of text never fills 40% of the page width, a bar does
    bars = []
    for y0, y1 in _runs(rows, min_len=_px(5)):     # bars are at least 5pt tall
        # Within that band, look for at least 100pt of solid black going across
        xs = _runs(dark[y0:y1].mean(axis=0) > 0.8, min_len=_px(100))
        if xs:
            bar = {"x0": xs[0][0] * SCALE, "x1": xs[-1][1] * SCALE,
                   "top": y0 * SCALE, "bottom": y1 * SCALE}
            if bar["x1"] - bar["x0"] >= MIN_BAR_WIDTH:
                bars.append(bar)
    return bars


MAX_SKEW = 5      # degrees. If a scan is crooked more than this, someone needs to rescan it


def _skew_angle(img):
    """Figures out how crooked the page is and returns the angle to rotate it by.

    It tries rotating the page a bunch of different amounts and keeps whichever one
    makes the dark pixels stack up into the fewest rows. When the page is straight,
    every line of text and every table border sits flat on the same rows of pixels.
    When it's crooked they smear across a lot of rows.

    I used to measure the tilt off the black bar, but past about 1 degree the bar is
    too slanted to even find, so this uses the whole page instead."""
    def score(small, angle):
        dark = np.asarray(small.rotate(angle, resample=Image.BILINEAR, fillcolor=255)) < 128
        rows = dark.sum(axis=1).astype(np.float64)
        return float((rows ** 2).sum())    # squaring makes a few full rows beat a lot of half-full ones

    # First a rough pass on a small copy of the page so it's fast, then a closer look
    # around the best angle on a bigger copy
    coarse_img, fine_img = img.reduce(4), img.reduce(2)
    coarse = max(np.arange(-MAX_SKEW, MAX_SKEW + 0.01, 0.25), key=lambda a: score(coarse_img, a))
    fine = max(np.arange(coarse - 0.25, coarse + 0.26, 0.05), key=lambda a: score(fine_img, a))
    return round(float(fine), 2)


def _load(path):
    """Turns page 1 into an image, straightens it, and finds the black bars."""
    img = convert_from_path(path, dpi=OCR_DPI, first_page=1, last_page=1)[0].convert("L")
    angle = _skew_angle(img)
    if abs(angle) >= 0.05:          # don't bother rotating if it's basically straight
        img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    lum = np.asarray(img, dtype=np.float32)    # the image as numbers, 0 is black and 255 is white
    bars = _dark_bars(lum)
    if not bars:
        raise ValueError("Couldn't find the 'Work Order Detail' bar. Is this a Catalyst work order?")
    return img, lum, bars, angle


def _page_grey(lum, bar, X):
    """Works out what counts as grey and what counts as white on this page.

    I used to use fixed numbers (165 to 228 was grey), but that only fit the emailed PDFs.
    On the copier scan the grey cells come out way lighter, around 236, so nothing on the
    page counted as grey and the grid, Description and contacts table all got missed.
    So now it samples the grey right off the page, from the W.O. # label cell just under
    the bar, and anything halfway between that and the paper white counts as white.

    Gives back two True/False pictures of the page: grey, and not white (grey or text)."""
    area = lum[_px(bar["bottom"]) + 3:_px(bar["bottom"] + 15), _px(X(76)):_px(X(134))]
    grey = float(np.median(area[area > 150]))      # > 150 leaves out the label's text
    white = float(np.percentile(lum, 90))           # most of the page is blank paper
    if white - grey < 6:
        # The grey is basically white, so there's nothing to go off of. Use the old numbers
        grey, white = 204.0, 255.0
    cutoff = (grey + white) / 2
    return (lum >= grey - 25) & (lum < cutoff), lum < cutoff


# ---------- Reading text ----------

def _clean(line):
    """Fixes the usual junk Tesseract puts in a line."""
    line = line.strip(" |[]{}_‘’“”`")                        # bits of the cell border and stray quotes
    line = re.sub(r"\s*@\s*", "@", line)                      # "name @ gmail.com" -> "name@gmail.com"
    # Underscores are usually a border getting read as text ("200N__,"), but keep them
    # when they're in the middle of a word so emails like john_doe@ still work
    line = re.sub(r"(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])", "", line)
    return line


def _ocr_cell(img, lum, x0, top, x1, bottom, psm=6):
    """OCRs one cell by itself. Tesseract does way better on a small crop than on the
    whole page, especially with short stuff like "No" or "6".
    psm 6 reads it as a block of text, psm 7 reads it as one line."""
    box = [_px(x0), _px(top), _px(x1), _px(bottom)]
    # If there's barely anything dark in the cell it's empty. Skip it, otherwise
    # Tesseract will make something up out of the specks
    if (lum[box[1]:box[3], box[0]:box[2]] < 128).sum() < 15:
        return ""
    crop = ImageOps.expand(img.crop(box), border=20, fill=255)  # Tesseract reads better with some white space around it
    text = pytesseract.image_to_string(crop, lang="eng", config=f"--oem 3 --psm {psm}")
    return "\n".join(ln for ln in map(_clean, text.splitlines()) if ln)


# ---------- The parts that move around ----------

def _description(img, lum, greyish, desc_bar, s):
    """Reads the Description box. It gets taller the more text there is, so I can't use
    the template. Instead it follows the grey label cell on the left down until the
    grey stops, and that's where the box ends."""
    # A strip down the inside of the grey label cell
    col = greyish[:, _px(desc_bar["x0"] + 2 * s):_px(desc_bar["x0"] + 100 * s)].mean(axis=1) > 0.4
    y = _px(desc_bar["bottom"]) + 2
    while y < len(col) and not col[y]:            # get past the border line under the bar
        y += 1
    y_start = y
    while y < len(col) and col[y]:                # go down until it's not grey anymore
        y += 1
    # The text is everything to the right of the label cell
    return _ocr_cell(img, lum, desc_bar["x0"] + 105 * s, y_start * SCALE + 1,
                     desc_bar["x1"] - 1, y * SCALE - 1)


def _contacts(img, lum, greyish, bar, y_top, y_bottom, s, warnings):
    """Reads the "Contacts Named On Lease" table, which is somewhere between y_top
    and y_bottom. It can have any number of rows, so it has to be found every time.

    The header row is the first grey stripe. Each column header is its own grey cell
    with a thin border between them, so every separate patch of grey across the stripe
    is one column. Under that, the thin black lines are the lines between rows.

    If the grey doesn't give 6 columns (on the copier scan the cells have black borders
    and the grey is really light), the columns come from the black lines going up and
    down the header instead. If there's no grey header at all, the header is the first
    two long lines going across."""
    dark = lum < 128
    y_lo, y_hi = _px(y_top), _px(y_bottom)
    bx0, bx1 = _px(bar["x0"]), _px(bar["x1"])

    # Find the header: the first stripe of grey that's at least 6pt tall
    bands = _runs(greyish[y_lo:y_hi, bx0:bx1].mean(axis=1) > 0.3, min_len=_px(6))
    if bands:
        h0, h1 = y_lo + bands[0][0], y_lo + bands[0][1]
    else:
        # No grey, so look for the lines across the top and bottom of the header row
        long_lines = _runs(dark[y_lo:y_hi, bx0:bx1].mean(axis=1) > 0.5, 1)
        pair = next(((a, b) for a, b in zip(long_lines, long_lines[1:])
                     if _px(6) <= b[0] - a[1] <= _px(20)), None)
        if not pair:
            return []                             # no table on this one
        h0, h1 = y_lo + pair[0][1], y_lo + pair[1][0]

    # Find the columns. Only look at the middle of the stripe so the borders
    # above and below it don't get counted.
    # I used to OCR the header words to find the columns, but Tesseract read "Name" as
    # "IN ame" because of the border line and the whole table got skipped.
    cols = _runs(greyish[h0 + 3:h1 - 3].mean(axis=0) > 0.3, min_len=_px(5))
    if len(cols) != len(CONTACT_COLUMNS):
        # Try the black lines going up and down the header. Each column is the space between two of them
        edges = _runs(dark[h0 + 3:h1 - 3, bx0 - _px(10):].mean(axis=0) > 0.8, 1)
        edges = [(bx0 - _px(10) + a, bx0 - _px(10) + b) for a, b in edges]
        cols = [(left[1], right[0]) for left, right in zip(edges, edges[1:]) if right[0] - left[1] >= _px(5)]
    if len(cols) != len(CONTACT_COLUMNS):
        warnings.append(f"Contacts table: expected {len(CONTACT_COLUMNS)} columns, found {len(cols)}; skipped")
        return []
    tx0, tx1 = cols[0][0], cols[-1][1]            # left and right side of the whole table

    # Find the lines between rows. Each one is a row of pixels that's mostly black
    line_rows = dark[h1 - 3:y_hi, tx0:tx1].mean(axis=1) > 0.5
    lines = [(h1 - 3 + a, h1 - 3 + b) for a, b in _runs(line_rows, 1)]   # top and bottom of each line
    table = []
    for (_, top), (bottom, _) in zip(lines, lines[1:]):   # a row is from under one line to above the next
        if (bottom - top) * SCALE > 20 * s:      # too big a gap means the table's over
            break
        # Crop inside the border lines. If any of the border gets in the picture
        # Tesseract reads worse ("nicolefregozo" was coming out "nicolefre 0Z0")
        row = {name: _ocr_cell(img, lum, (x0 + 1) * SCALE, (top + 1) * SCALE,
                               (x1 - 1) * SCALE, (bottom - 1) * SCALE, psm=7).replace("\n", " ")
               for name, (x0, x1) in zip(CONTACT_COLUMNS, cols)}
        if any(row.values()):
            table.append(row)
    return table


# ---------- The top grid ----------

def _ink_lines(dark, x0, x1, y0, y1):
    """Finds each line of text in one column, between y0 and y1 (all in px).
    Gives back (top, bottom) in px for each line. Anything shorter than 3pt is a
    speck and gets dropped."""
    has_ink = (dark[y0:y1, x0:x1].sum(axis=1) >= 2)    # 2 pixels so one speck doesn't count
    lines = []
    for a, b in _runs(has_ink, 1):
        # Little breaks under 1.5pt are still the same line (the dot on an i, a comma)
        if lines and (y0 + a) - lines[-1][1] < _px(1.5):
            lines[-1][1] = y0 + b
        else:
            lines.append([y0 + a, y0 + b])
    return [(a, b) for a, b in lines if b - a >= _px(3)]


def _rows_for_lines(lines, labels):
    """Figures out which row each line of a value column goes with. Gives back a row
    number for each line.

    A line that overlaps a label from top to bottom goes with that label's row. Every
    value overlaps its own label somewhere, but the top or bottom line of a tall value
    (like the email under Managed By) can stick out past it. Those go with whichever
    line next to them is closer, since lines in the same cell are spaced evenly and the
    gap between rows is bigger because of the padding on both cells."""
    rows = []
    for a, b in lines:
        overlap = [min(b, lb) - max(a, la) for la, lb in labels]
        best = max(range(len(labels)), key=lambda i: overlap[i])
        rows.append(best if overlap[best] > 0 else None)

    # Keep filling in from the neighbors until nothing changes
    changed = True
    while changed:
        changed = False
        for i, row in enumerate(rows):
            if row is not None:
                continue
            gaps = []
            if i > 0 and rows[i - 1] is not None:
                gaps.append((lines[i][0] - lines[i - 1][1], rows[i - 1]))
            if i + 1 < len(rows) and rows[i + 1] is not None:
                gaps.append((lines[i + 1][0] - lines[i][1], rows[i + 1]))
            if gaps:
                rows[i] = min(gaps)[1]
                changed = True

    # Anything still left (a column with no lines touching a label at all) goes to the closest label
    for i, row in enumerate(rows):
        if row is None:
            mid = (lines[i][0] + lines[i][1]) / 2
            rows[i] = min(range(len(labels)), key=lambda j: abs((labels[j][0] + labels[j][1]) / 2 - mid))
    return rows


def _grid_bottom(not_white, bar, X):
    """Where the top grid ends. The left label column is grey (or text) all the way down
    the grid, so go down from the bar until it turns white.
    It has to stay white for 3pt before it counts. On the copier scan there's a thin
    light line between some of the grey cells and it was stopping on that."""
    col = not_white[:, _px(X(74)):_px(X(136))].mean(axis=1) > 0.5
    y = _px(bar["bottom"]) + 2
    white_run = 0
    while y < len(col) and white_run < _px(3):
        white_run = 0 if col[y] else white_run + 1
        y += 1
    return (y - white_run) * SCALE


def _top_grid(img, lum, not_white, bar, X, Y, s, warnings):
    """Reads the top grid (W.O. #, Location, Priority, and so on).

    The rows aren't always the same height. A row gets taller when something in it
    takes more lines, like a longer email under Managed By, and that moves every row
    under it. There aren't any lines between the rows to go off of either, the grey
    cells just run into each other. So the rows get found from the text instead:
      - The left labels (W.O. #, Location, ... Age) are always one line each, so they
        show up as 7 separate blocks. Each one marks a row.
      - Every value overlaps its own row's label somewhere, and never the label above
        or below it. So each line of text in a value column goes with the label it
        lines up with (_rows_for_lines has the details).
    If it doesn't find 7 labels it falls back to the template row heights and adds a warning."""
    dark = lum < 128
    top_px = _px(bar["bottom"]) + 2
    grid_bottom = _grid_bottom(not_white, bar, X)
    bottom_px = _px(grid_bottom)
    inset = 1.5 * s

    # Pull in 3pt from each side of a column so the edges of the cells don't count as text
    labels = _ink_lines(dark, _px(X(72) + 3 * s), _px(X(137.5) - 3 * s), top_px, bottom_px)
    use_template = len(labels) != len(TEMPLATE_LABELS)
    if use_template:
        warnings.append(f"Top grid: expected {len(TEMPLATE_LABELS)} labels on the left, found {len(labels)}; "
                        "used the template row heights, so check every field")
        grid_bottom = Y(TEMPLATE_ROWS[-1])

    # First work out where the text is in each cell, one column at a time
    spans_by_col = []
    for x0, x1 in TEMPLATE_VALUE_COLS:
        if use_template:
            # The old way: every row is where the template says it is
            spans = [(Y(t) + inset, Y(b) - inset) for t, b in zip(TEMPLATE_ROWS, TEMPLATE_ROWS[1:])]
        else:
            # Work out which row each line goes with, then make each cell tall enough to fit its lines
            lines = _ink_lines(dark, _px(X(x0) + 2 * s), _px(X(x1) - 2 * s), top_px, bottom_px)
            spans = [None] * len(labels)
            for (a, b), row in zip(lines, _rows_for_lines(lines, labels)):
                t, bt = a * SCALE - 2 * s, b * SCALE + 2 * s
                if spans[row]:
                    t, bt = min(t, spans[row][0]), max(bt, spans[row][1])
                spans[row] = (t, bt)
        spans_by_col.append(spans)

    # Then read them row by row so the fields come out in the same order as text.py
    fields, ambiguous = {}, []
    for row, labels_in_row in enumerate(TEMPLATE_LABELS):
        for (x0, x1), spans, label in zip(TEMPLATE_VALUE_COLS, spans_by_col, labels_in_row):
            span = spans[row]
            # The text starts right up against the left side of the cell, so don't trim that side
            value = _ocr_cell(img, lum, X(x0) - 0.5 * s, span[0], X(x1) - inset, span[1]) if span else ""
            if isinstance(label, str):
                fields[label] = value
            else:
                # The cell with two labels in it gets split the same way as in text.py
                fields.update(split_shared_cell(value.splitlines(), list(label)))
                if value:
                    ambiguous.append(list(label))
    return fields, ambiguous, grid_bottom


# ---------- Putting it together ----------

def parse_scan(path):
    """Reads everything off a scanned work order. Gives back the same thing as
    parse_text in text.py, just with "source" set to "ocr"."""
    img, lum, bars, angle = _load(path)
    warnings = []
    if abs(angle) >= MAX_SKEW - 0.25:
        warnings.append(f"Page is tilted at least {MAX_SKEW} degrees; it may not be fully straightened, check every field")

    # Line the template up with the "Work Order Detail" bar on this scan.
    # s is how much bigger or smaller the scan is than the template, and ox/oy is how
    # far it's shifted. X() and Y() turn a template position into a spot on this scan.
    bar = bars[0]
    s = (bar["x1"] - bar["x0"]) / (TEMPLATE_BAR[2] - TEMPLATE_BAR[0])
    ox, oy = bar["x0"] - TEMPLATE_BAR[0] * s, bar["top"] - TEMPLATE_BAR[1] * s
    X = lambda x: x * s + ox
    Y = lambda y: y * s + oy

    greyish, not_white = _page_grey(lum, bar, X)
    fields, ambiguous, grid_bottom = _top_grid(img, lum, not_white, bar, X, Y, s, warnings)

    # "Description of Work" is the last black bar, and it has to be below the grid
    desc_bar = bars[-1] if len(bars) > 1 and bars[-1]["top"] > grid_bottom else None
    fields["Description"] = _description(img, lum, greyish, desc_bar, s) if desc_bar else ""
    if not desc_bar:
        warnings.append("Couldn't find the 'Description of Work' bar")

    # The contacts table sits between the grid and the Description bar
    table_bottom = desc_bar["top"] if desc_bar else lum.shape[0] * SCALE
    contacts = _contacts(img, lum, greyish, bar, grid_bottom + 5, table_bottom, s, warnings)

    return {"source": "ocr", "fields": fields, "contacts": contacts,
            "ambiguous": ambiguous, "warnings": warnings}
