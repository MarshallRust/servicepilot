"""
Makes the training data for the work order model.

For each example it makes up a job, prints it as a PDF in one of the layouts in layouts.py,
sometimes turns that into a crooked, noisy scan, then reads it back with the same code the
server uses (parsers/page.py, and Tesseract for scans). So the model trains on exactly the
kind of text it'll get for real, OCR mistakes and all.

The answer for each field is what got printed, but only if it can still be found in the text
that came back. If OCR mangled a phone number, the answer for it is blank, because the server
throws out anything that isn't in the text anyway (model.extract). A work order whose
description didn't survive gets skipped.

    cd backend
    python -m training.make_data                       # 3000 examples, about 15-25 minutes
    python -m training.make_data --count 200 --samples training/samples   # a quick look

Writes training/data/{train,valid,test}.jsonl, the files mlx_lm.lora reads, and
training/data/meta/{train,valid,test}.jsonl with each example's text and answer for score.py.
"""
import argparse
import io
import json
import multiprocessing
import re
import sys
import tempfile
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parsers import page as pages                       # noqa: E402
from parsers.general import model                       # noqa: E402
from parsers.general.keywords import PHONE              # noqa: E402

from .fake import Fake                                   # noqa: E402
from .layouts import BLANK_LAYOUTS, OTHER_LAYOUTS, WIDE, WORK_ORDER_LAYOUTS, Doc, record  # noqa: E402

HERE = Path(__file__).resolve().parent
TEXT_FIELDS = ["work_order_number", "company", "tenant_name", "street_address", "unit", "city_state_zip", "description"]


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def spaced(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def find_span(value, text):
    """The value as it appears in the text: as is when it's there word for word, otherwise the
    closest run of words (OCR turns "Ironwood" into "lronwood"). Blank when nothing is close."""
    if not value:
        return ""
    target = norm(value)
    if f" {spaced(value)} " in f" {spaced(text)} ":     # there word for word (punctuation aside)
        return value
    if len(target) <= 4:          # "E" or "12" would fuzzy-match half the page
        return ""
    words = text.split()
    n = len(value.split())
    best, best_span = 0.0, ""
    for size in range(max(1, n - 2), n + 3):
        for i in range(0, len(words) - size + 1):
            span = " ".join(words[i:i + size])
            m = SequenceMatcher(None, target, norm(span), autojunk=False)
            if m.real_quick_ratio() < best or m.quick_ratio() < best:
                continue
            r = m.ratio()
            if r > best:
                best, best_span = r, span
    if best < 0.86:
        return ""
    # OCR's version, minus any label colon or trailing comma it picked up
    return best_span.strip(" ,;:|").removeprefix(":").strip()


def description_span(value, text):
    """Like find_span, but a description can also be split up, when a table cell wraps and other
    columns' lines land in between. The server only wants 70% of its words in the PDF
    (model.extract), so the whole description still counts if nearly all its words are there."""
    span = find_span(value, text)
    if span or not value:
        return span
    words = re.findall(r"[a-z0-9']+", value.lower())
    have = set(re.findall(r"[a-z0-9']+", text.lower()))
    return value if words and sum(w in have for w in words) / len(words) >= 0.9 else ""


def phone_span(value, text):
    """The phone number written the way the text has it."""
    if not value:
        return ""
    digits = re.sub(r"\D", "", value)[-10:]
    for m in PHONE.finditer(text):
        if re.sub(r"\D", "", m.group(0))[-10:] == digits:
            return " ".join(m.group(0).split())     # a number that wrapped onto two lines is still one line
    return ""


def priority_seen(rec, text):
    if rec["prio_pattern"]:
        return re.search(rec["prio_pattern"], text) is not None
    return bool(rec["prio_printed"]) and bool(find_span(rec["prio_printed"], text))


def scan(pdf_path, out_path, f):
    """Prints the PDF to an image and messes it up like a phone photo or an old scanner would."""
    from pdf2image import convert_from_path
    dpi = f.pick([120, 150, 150, 200, 200, 250])
    img = convert_from_path(str(pdf_path), dpi=dpi, first_page=1, last_page=1)[0].convert("L")
    rng = np.random.default_rng(f.r.randint(0, 2**31))
    if f.chance(0.85):
        img = img.rotate(f.r.uniform(-2.5, 2.5), expand=True, fillcolor=255, resample=Image.BICUBIC)
    if f.chance(0.5):
        img = img.filter(ImageFilter.GaussianBlur(f.r.uniform(0.3, 1.1)))
    a = np.asarray(img, dtype=np.float32)
    if f.chance(0.6):                                     # uneven lighting across the page
        ramp = np.linspace(f.r.uniform(0.78, 1.0), 1.0, a.shape[1], dtype=np.float32)
        a = a * (ramp if f.chance(0.5) else ramp[::-1])[None, :]
    a = a * f.r.uniform(0.8, 1.05) + f.r.uniform(-15, 20)  # contrast and brightness
    a += rng.normal(0, f.r.uniform(0, 14), a.shape)       # grain
    if f.chance(0.4):                                     # specks
        k = int(a.size * f.r.uniform(0.0002, 0.001))
        a[rng.integers(0, a.shape[0], k), rng.integers(0, a.shape[1], k)] = rng.uniform(0, 90, k)
    img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=f.r.randint(30, 85))
    Image.open(buf).save(out_path, "PDF", resolution=dpi)


def split_of(seed):
    return {0: "test", 1: "valid"}.get(seed % 20, "train")


def make_one(args):
    """One example, or None when the page didn't fit or the OCR wrecked it."""
    seed, scan_share, keep_pdf = args
    for attempt in range(4):
        f = Fake(seed * 7919 + attempt)
        roll = f.r.random()
        kind = "work_order" if roll < 0.86 else "blank" if roll < 0.91 else "not_work_order"
        if kind == "work_order":
            names = list(WORK_ORDER_LAYOUTS)
            layout = f.r.choices(names, weights=[WORK_ORDER_LAYOUTS[n][1] for n in names])[0]
            draw = WORK_ORDER_LAYOUTS[layout][0]
        elif kind == "blank":
            layout = f.pick(BLANK_LAYOUTS)
            draw = WORK_ORDER_LAYOUTS[layout][0]
        else:
            layout = f.pick(list(OTHER_LAYOUTS))
            draw = OTHER_LAYOUTS[layout]
        rec = record(f, kind)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "wo.pdf"
            d = Doc(pdf, f, wide=layout in WIDE)
            draw(d, rec)
            d.save()
            if rec.get("_image") is not None:     # a screenshot layout: the page is just the picture
                rec.pop("_image").save(pdf, "PDF", resolution=150)
            if d.overflow:
                continue
            scanned = f.chance(scan_share)
            if scanned:
                scan(pdf, Path(tmp) / "scan.pdf", f)
                pdf = Path(tmp) / "scan.pdf"
            page = pages.load(pdf)
            pdf_bytes = pdf.read_bytes() if keep_pdf else None
        text = pages.layout_text(page)
        if len(text) > model.MAX_CHARS - 200 or not text.strip():
            continue

        answer = dict(rec["truth"])
        if kind == "work_order":
            for k in TEXT_FIELDS:
                answer[k] = (description_span if k == "description" else find_span)(answer[k], text)
            answer["tenant_phone"] = phone_span(answer["tenant_phone"], text)
            if answer["priority"] != "not stated" and not priority_seen(rec, text):
                answer["priority"] = "not stated"
            if not answer["description"]:
                return {"seed": seed, "dropped": f"description lost ({page['source']})", "layout": layout}
        answer = {k: answer[k] for k in model.FIELDS}
        return {
            "seed": seed, "split": split_of(seed), "layout": layout, "kind": kind, "source": page["source"],
            "scanned": scanned,
            "messages": [{"role": "user", "content": model.prompt_for(text, page["source"])},
                         {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}],
            "meta": {"seed": seed, "layout": layout, "kind": kind, "source": page["source"], "text": text,
                     "expected": answer, "printed": rec["truth"]},
            "pdf": pdf_bytes,
        }
    return {"seed": seed, "dropped": "didn't fit on the page", "layout": "?"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--count", type=int, default=3000, help="how many examples to try for (default 3000)")
    ap.add_argument("--out", default=str(HERE / "data"))
    ap.add_argument("--scan-share", type=float, default=0.3, help="share that become scans (default 0.3)")
    ap.add_argument("--start", type=int, default=1, help="first seed, change it to get a different set")
    ap.add_argument("--workers", type=int, default=max(1, multiprocessing.cpu_count() - 1))
    ap.add_argument("--samples", help="also save a few PDFs per layout here, to look at")
    a = ap.parse_args()

    out = Path(a.out)
    (out / "meta").mkdir(parents=True, exist_ok=True)
    seen, kept = Counter(), []
    dropped = Counter()
    started = time.time()
    jobs = [(s, a.scan_share, bool(a.samples)) for s in range(a.start, a.start + a.count)]
    with multiprocessing.Pool(a.workers) as pool:
        for i, ex in enumerate(pool.imap(make_one, jobs, chunksize=2), 1):
            if "dropped" in ex:
                dropped[ex["dropped"]] += 1
            else:
                kept.append(ex)
                if a.samples and ex["pdf"] and seen[(ex["layout"], ex["source"])] < 2:
                    seen[(ex["layout"], ex["source"])] += 1
                    s = Path(a.samples)
                    s.mkdir(parents=True, exist_ok=True)
                    name = f"{ex['layout']}_{ex['source']}_{ex['seed']}"
                    (s / f"{name}.pdf").write_bytes(ex["pdf"])
                    (s / f"{name}.json").write_text(json.dumps(ex["meta"]["expected"], indent=2))
            if i % 100 == 0 or i == len(jobs):
                rate = i / (time.time() - started)
                print(f"  {i}/{len(jobs)}  ({rate:.1f} a second, about {(len(jobs) - i) / rate / 60:.0f} min left)", flush=True)

    for split in ("train", "valid", "test"):
        rows = [ex for ex in kept if ex["split"] == split]
        with open(out / f"{split}.jsonl", "w") as fh:
            for ex in rows:
                fh.write(json.dumps({"messages": ex["messages"]}, ensure_ascii=False) + "\n")
        with open(out / "meta" / f"{split}.jsonl", "w") as fh:
            for ex in rows:
                fh.write(json.dumps(ex["meta"], ensure_ascii=False) + "\n")

    n = len(kept)
    print(f"\n{n} examples in {time.time() - started:.0f}s: "
          + ", ".join(f"{s} {sum(ex['split'] == s for ex in kept)}" for s in ("train", "valid", "test")))
    print("  kinds:   " + ", ".join(f"{k} {v}" for k, v in Counter(ex["kind"] for ex in kept).most_common()))
    print("  read as: " + ", ".join(f"{k} {v}" for k, v in Counter(ex["source"] for ex in kept).most_common()))
    print("  layouts: " + ", ".join(f"{k} {v}" for k, v in Counter(ex["layout"] for ex in kept).most_common()))
    wo = [ex["meta"]["expected"] for ex in kept if ex["kind"] == "work_order"]
    if wo:
        print("  work orders with each field filled in: " + ", ".join(
            f"{k} {sum(bool(e[k]) and e[k] != 'not stated' for e in wo) / len(wo):.0%}" for k in model.FIELDS[1:]))
        ocr = [ex["meta"] for ex in kept if ex["kind"] == "work_order" and ex["source"] == "ocr"]
        if ocr:
            lost = Counter(k for m in ocr for k in TEXT_FIELDS + ["tenant_phone"]
                           if m["printed"][k] and not m["expected"][k])
            print("  fields OCR made unreadable on scans: " + (", ".join(f"{k} {v / len(ocr):.0%}" for k, v in lost.most_common()) or "none"))
    longest = max(len(ex["messages"][0]["content"]) + len(ex["messages"][1]["content"]) for ex in kept)
    print(f"  longest example: {longest} characters (about {longest // 3.5:.0f} tokens)")
    if dropped:
        print("  skipped: " + ", ".join(f"{k} {v}" for k, v in dropped.most_common()))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
