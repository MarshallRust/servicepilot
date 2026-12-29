"""
Scorecard: how well a model reads work orders, field by field. Run from the backend folder.

    # on the box, through Ollama, exactly the way the server asks
    .venv/bin/python -m training.score --model qwen3.5:0.8b
    .venv/bin/python -m training.score --model servicepilot-reader
    .venv/bin/python -m training.score --compare qwen3.5:0.8b servicepilot-reader

    # on the Mac, straight from training, before exporting anything
    training/.venv/bin/python -m training.score --mlx training/adapters
    training/.venv/bin/python -m training.score --mlx base           # the untrained model
    training/.venv/bin/python -m training.score --compare mlx-base mlx-adapters

It scores two sets of work orders the model never trained on:
  made-up  training/data/meta/test.jsonl, held out by make_data.py. --data data/round2 uses
           training/data/round2/meta/test.jsonl instead (the round 2 layouts)
  real     training/data/meta/real.jsonl: the hand-made PDFs in tests/fixtures, plus any real
           PDFs you point --prepare-real at. Make it once on a machine that has Tesseract:
               .venv/bin/python -m training.score --prepare-real pdfs/
           Real Catalyst PDFs get their answers from the Catalyst reader, which is exact.
           --real data/real/real_test.jsonl scores on real uploads from the box instead, the
           held-out ones people saved work orders from (backend/tools/export_reads.py)

Each run is saved to training/results/<name>.json so --compare can line runs up.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parsers.general import model   # noqa: E402

HERE = Path(__file__).resolve().parent
META = HERE / "data" / "meta"
RESULTS = HERE / "results"
RAW_FIELDS = ["is_work_order", "work_order_number", "company", "tenant_name", "tenant_phone", "street_address",
              "unit", "city_state_zip", "description", "priority"]
FINAL_FIELDS = ["num", "company", "customer", "phone", "address", "description", "priority"]


def spaced(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def words_match(got, want, need=0.8):
    """For long text: right if the words mostly line up (F1 of the words)."""
    g, w = spaced(got).split(), spaced(want).split()
    if not g or not w:
        return not g and not w
    common = sum(min(g.count(x), w.count(x)) for x in set(w))
    if not common:
        return False
    p, r = common / len(g), common / len(w)
    return 2 * p * r / (p + r) >= need


LEGAL = {"llc", "inc", "co", "corp", "ltd", "pllc", "lc"}


def describes(got, want):
    """For a description: most of the words in the answer key are there, and it didn't paste in
    half the page with them. A fuller description than the key's counts as right."""
    g, w = spaced(got).split(), spaced(want).split()
    if not g or not w:
        return not g and not w
    common = sum(min(g.count(x), w.count(x)) for x in set(w))
    return common / len(w) >= 0.6 and len(g) <= max(40, 3 * len(w) + 8)


def same(field, got, want):
    if field == "is_work_order":
        return bool(got) == bool(want)
    if field in ("tenant_phone", "phone"):
        return re.sub(r"\D", "", str(got or ""))[-10:] == re.sub(r"\D", "", str(want or ""))[-10:]
    if field == "description":
        return describes(got, want)
    if field == "address":
        return words_match(got, want)
    if field == "priority":
        return str(got or "").strip().lower() == str(want or "").strip().lower()
    if field == "company":          # "Catalyst Property Management LLC" is the same company
        return [x for x in spaced(got).split() if x not in LEGAL] == [x for x in spaced(want).split() if x not in LEGAL]
    if field in ("customer", "tenant_name"):    # a middle initial or not, same person
        return [x for x in spaced(got).split() if len(x) > 1] == [x for x in spaced(want).split() if len(x) > 1]
    return spaced(got) == spaced(want)


# ---------- the two ways to ask a model ----------

def ollama_asker(name):
    model.MODEL = name
    return model.ask


def mlx_asker(adapter, base=None):
    import yaml
    from mlx_lm import generate, load
    from mlx_lm.sample_utils import make_sampler
    base = base or yaml.safe_load(open(HERE / "lora_config.yaml"))["model"]
    m, tok = load(base, adapter_path=adapter)
    sampler = make_sampler(temp=0.0)

    def ask(text, source):
        msgs = [{"role": "user", "content": model.prompt_for(text, source)}]
        prompt = tok.apply_chat_template(msgs, add_generation_prompt=True, enable_thinking=False)
        out = generate(m, tok, prompt=prompt, max_tokens=700, sampler=sampler)
        out = re.sub(r"(?s)<think>.*?</think>", "", out)
        try:
            return json.loads(out[out.index("{"):out.rindex("}") + 1])
        except ValueError:
            said = " ".join(out.split())[:160]
            raise model.ModelUnavailable(f"The model sent back something that wasn't JSON: {said!r}")
    return ask


# ---------- scoring ----------

def load(path, limit):
    if not path.exists():
        return []
    rows = [json.loads(line) for line in open(path)]
    return rows[:limit] if limit else rows


def score_made_up(ask, rows):
    """Compares the model's raw answer to the answer key, field by field."""
    right = {f: 0 for f in RAW_FIELDS}
    made_up = broken = 0
    seconds = []
    misses = []
    for i, row in enumerate(rows, 1):
        t = time.time()
        try:
            got = ask(row["text"], row["source"])
        except model.ModelUnavailable as e:
            if "JSON" not in str(e):
                raise
            got, broken = {}, broken + 1
        seconds.append(time.time() - t)
        plain = model._norm(row["text"])
        for f in RAW_FIELDS:
            if same(f, got.get(f), row["expected"][f]):
                right[f] += 1
            elif len(misses) < 400:
                misses.append({"seed": row["seed"], "layout": row["layout"], "field": f,
                               "got": got.get(f), "want": row["expected"][f]})
            v = got.get(f)
            if f not in ("is_work_order", "priority", "description") and isinstance(v, str) and v.strip() \
                    and model._norm(v) not in plain:
                made_up += 1
        print(f"\r  made-up set: {i}/{len(rows)}", end="", flush=True)
    print()
    n = len(rows)
    return {"n": n, "fields": {f: right[f] / n for f in RAW_FIELDS},
            "all_right": None, "made_up_values": made_up, "broken_answers": broken,
            "avg_seconds": sum(seconds) / n, "misses": misses}


def score_real(ask, rows):
    """Runs the server's whole model path (model.extract, with its checks) and compares the
    finished fields to the known answers."""
    model.ask = ask
    right = {f: 0 for f in FINAL_FIELDS}
    whole = 0
    seconds, misses = [], []
    for i, row in enumerate(rows, 1):
        t = time.time()
        try:
            fields, is_wo, _ = model.extract(row["text"], row["source"])
        except model.ModelUnavailable as e:
            if "JSON" not in str(e):
                raise
            fields, is_wo = {}, True
        seconds.append(time.time() - t)
        want = row["expected"]
        if want.get("blank"):
            ok = not any(fields.get(f) for f in ("num", "customer", "phone", "address", "description"))
            right = {f: right[f] + ok for f in FINAL_FIELDS}
            whole += ok
            continue
        fields = dict(fields)
        fields["priority"] = fields.get("priority") or "normal"      # what read() does when there's none
        all_ok = True
        for f in FINAL_FIELDS:
            if same(f, fields.get(f), want.get(f)):
                right[f] += 1
            else:
                all_ok = False
                misses.append({"name": row["name"], "field": f, "got": fields.get(f), "want": want.get(f)})
        whole += all_ok
        print(f"\r  real set: {i}/{len(rows)}", end="", flush=True)
    print()
    n = len(rows)
    return {"n": n, "fields": {f: right[f] / n for f in FINAL_FIELDS}, "all_right": whole / n,
            "avg_seconds": sum(seconds) / n, "misses": misses}


def show(name, res):
    print(f"\n{name}")
    for part in ("made_up", "real"):
        r = res.get(part)
        if not r:
            continue
        print(f"  {'made-up test set' if part == 'made_up' else 'real PDFs'} ({r['n']}), {r['avg_seconds']:.1f}s each")
        for f, v in r["fields"].items():
            print(f"    {f:20} {v:6.0%}")
        if r.get("all_right") is not None:
            print(f"    {'every field right':20} {r['all_right']:6.0%}")
        if part == "made_up":
            print(f"    made-up values: {r['made_up_values']} (the server throws these out)   broken answers: {r['broken_answers']}")


def compare(names):
    runs = []
    for n in names:
        p = RESULTS / f"{n.replace('/', '_').replace(':', '_')}.json"
        if not p.exists():
            raise SystemExit(f"No saved run for {n}. Score it first: python -m training.score --model {n}")
        runs.append(json.loads(p.read_text()))
    for part, title in (("made_up", "made-up test set"), ("real", "real PDFs")):
        if not all(r.get(part) for r in runs):
            continue
        print(f"\n{title}" + "".join(f"{n[:22]:>24}" for n in names))
        for f in runs[0][part]["fields"]:
            print(f"  {f:20}" + "".join(f"{r[part]['fields'][f]:>24.0%}" for r in runs))
        if part == "real":
            print(f"  {'every field right':20}" + "".join(f"{r[part]['all_right']:>24.0%}" for r in runs))
        print(f"  {'seconds each':20}" + "".join(f"{r[part]['avg_seconds']:>24.1f}" for r in runs))


def prepare_real(pdf_dir):
    """Reads the fixture PDFs (and any real PDFs given) once and saves their text and answers,
    so scoring doesn't need Tesseract or the PDFs."""
    from parsers import catalyst
    from parsers import page as pages
    from parsers.catalyst.mapper import to_work_order
    rows = []
    fixtures = HERE.parent / "tests" / "fixtures"
    expected = json.loads((fixtures / "expected.json").read_text())
    for name, want in expected.items():
        p = pages.load(fixtures / f"{name}.pdf")
        rows.append({"name": name, "text": pages.layout_text(p), "source": p["source"], "expected": want})
    for pdf in sorted(Path(pdf_dir).glob("*.pdf")) if pdf_dir else []:
        raw = None
        if catalyst.detect(pdf):                 # the same steps parsers.parse_work_order takes
            try:
                raw = catalyst.parse(pdf)
            except ValueError:
                raw = None
        if not raw or not catalyst.looks_right(raw):
            print(f"  skipping {pdf.name}: no exact answer for it (only Catalyst PDFs have one)")
            continue
        work_order, _ = to_work_order(raw)
        p = pages.load(pdf)
        rows.append({"name": pdf.name, "text": pages.layout_text(p), "source": p["source"],
                     "expected": {k: work_order.get(k, "") for k in FINAL_FIELDS}})
    META.mkdir(parents=True, exist_ok=True)
    with open(META / "real.jsonl", "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    print(f"Saved {len(rows)} real PDFs to {META / 'real.jsonl'}. It has tenants' details in it, so it stays out of git")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", help="an Ollama model name (default: SP_MODEL, same as the server)")
    ap.add_argument("--mlx", metavar="ADAPTER_DIR", help="score an MLX adapter on the Mac instead of Ollama "
                    "(or 'base' for the untrained model)")
    ap.add_argument("--limit", type=int, help="only the first N made-up examples (quicker)")
    ap.add_argument("--data", default="data", help="which made-up test set, as a folder in training/ "
                    "(default data, the first round's)")
    ap.add_argument("--real", help="which real PDFs, as a file in training/ (default data/meta/real.jsonl). "
                    "data/real/real_test.jsonl is real uploads from the box (backend/tools/export_reads.py)")
    ap.add_argument("--compare", nargs="+", metavar="NAME", help="line up saved runs")
    ap.add_argument("--prepare-real", nargs="?", const="", metavar="PDF_DIR", help="build real.jsonl (see above)")
    a = ap.parse_args()

    if a.compare:
        return compare(a.compare)
    if a.prepare_real is not None:
        return prepare_real(a.prepare_real)

    if a.mlx:
        base = a.mlx == "base"                   # the untrained model, for a before and after on the Mac
        name, ask = ("mlx-base" if base else f"mlx-{Path(a.mlx).name}"), mlx_asker(None if base else a.mlx)
    else:
        name = a.model or model.MODEL
        ask = ollama_asker(name)
    if a.data.strip("/") != "data":
        name += "_" + Path(a.data).name          # so it doesn't overwrite a run on the first round's set
    if a.real:
        name += "_" + Path(a.real).stem
    made_up = load(HERE / a.data / "meta" / "test.jsonl", a.limit)
    real = load(HERE / a.real if a.real else META / "real.jsonl", None)
    if not made_up and not real:
        raise SystemExit(f"Nothing to score in {META}. Make the data first (README.md, step 1)")
    print(f"Scoring {name}")
    res = {"name": name, "made_up": score_made_up(ask, made_up) if made_up else None,
           "real": score_real(ask, real) if real else None}
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{name.replace('/', '_').replace(':', '_')}.json"
    out.write_text(json.dumps(res, indent=1))
    show(name, res)
    print(f"\nSaved to {out} (the misses are listed in there)")


if __name__ == "__main__":
    main()
