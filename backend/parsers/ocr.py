"""
OCR stuff that isn't tied to any one company's form.

skew_angle came out of catalyst/scan.py so the general reader straightens scans the
same way the Catalyst one does. ocr_words reads a whole page and gives back every word
with its box, in points (72 to an inch, 0 at the top), which is the same thing
pdfplumber gives for a text PDF. That way the general reader doesn't care which it got.
"""
import re

import numpy as np
from pdf2image import convert_from_path
from PIL import Image
from pytesseract import Output, pytesseract

DPI = 300


MAX_SKEW = 5      # degrees. If a scan is crooked more than this, someone needs to rescan it


def skew_angle(img):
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



def page_image(path, dpi=DPI):
    """Page 1 as a straightened greyscale picture. Gives back (img, angle)."""
    img = convert_from_path(path, dpi=dpi, first_page=1, last_page=1)[0].convert("L")
    angle = skew_angle(img)
    if abs(angle) >= 0.05:          # don't bother rotating if it's basically straight
        img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    return img, angle


def _runs(dark, length):
    """True for every pixel that's part of a straight dark run at least length pixels long,
    going left to right. Uses running sums so it's fast on a whole page."""
    c = np.cumsum(np.pad(dark, ((0, 0), (1, 0))).astype(np.int32), axis=1)
    full = (c[:, length:] - c[:, :-length]) >= length - 2      # a run with at most a 2 pixel break
    hit = np.zeros_like(dark)
    for k in range(length):                                      # mark every pixel inside each run
        hit[:, k:k + full.shape[1]] |= full
    return hit


def erase_lines(img, length=75):
    """Whites out table borders and underlines. Tesseract skips text that's boxed in by
    lines, so a form with a grid comes back with labels but no values unless the grid goes.
    75 pixels is a quarter inch at 300 DPI, longer than any stroke in a letter."""
    lum = np.asarray(img)
    dark = lum < 140
    lines = _runs(dark, length) | _runs(dark.T, length).T
    lines = lines | np.roll(lines, 1, 0) | np.roll(lines, -1, 0) | np.roll(lines, 1, 1) | np.roll(lines, -1, 1)
    out = lum.copy()
    out[lines] = 255
    return Image.fromarray(out)


def ocr_words(path):
    """OCRs page 1 and gives back (words, width, height). Each word is
    {text, x0, x1, top, bottom} in points."""
    img, _ = page_image(path)
    img = erase_lines(img)
    d = pytesseract.image_to_data(img, lang="eng", config="--oem 3 --psm 3", output_type=Output.DICT)
    s = 72 / DPI
    words = []
    for text, conf, x, y, w, h in zip(d["text"], d["conf"], d["left"], d["top"], d["width"], d["height"]):
        text, conf = text.strip(), float(conf)
        if not text or conf < 0:
            continue
        # Specks and table borders come out as low confidence junk like "|" or "_—"
        if conf < 40 and not any(ch.isalnum() for ch in text):
            continue
        # Tesseract mixes up I and l. No English word starts with l and then a consonant
        # like r or n, so "lronwood" has to be "Ironwood"
        if re.match(r"l[bcdfghjkmnpqrstvwxz]", text) and text not in ("lb", "lbs"):
            text = "I" + text[1:]
        words.append({"text": text, "x0": x * s, "x1": (x + w) * s, "top": y * s, "bottom": (y + h) * s})
    return words, img.width * s, img.height * s
