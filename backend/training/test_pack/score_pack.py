"""
Runs the test pack's PDFs through the same code the website uses when you upload a PDF, and
checks every field against answers.json. Run it from ServicePilot's backend folder.

On the Linux box, through Ollama (exactly what the website does):
    cd ~/servicepilot/backend
    .venv/bin/python training/test_pack/score_pack.py --model qwen3.5:0.8b
    .venv/bin/python training/test_pack/score_pack.py --model servicepilot-reader

On the Mac, straight from training (no Ollama, works without internet):
    cd "<the Service Pilot v2 folder>/backend"
    HF_HUB_OFFLINE=1 training/.venv/bin/python training/test_pack/score_pack.py --mlx base
    HF_HUB_OFFLINE=1 training/.venv/bin/python training/test_pack/score_pack.py --mlx training/adapters
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

PACK = Path(__file__).resolve().parent
sys.path.insert(0, str(Path.cwd()))
try:
    import parsers
    from parsers.general import model
except ImportError:
    raise SystemExit("Run this from ServicePilot's backend folder first, like: cd ~/servicepilot/backend")

FIELDS = ["num", "company", "customer", "phone", "address", "description", "priority"]


def words(s):
    return re.findall(r"[a-z0-9]+", str(s or "").lower())


def close_enough(field, got, want):
    if field == "phone":
        return re.sub(r"\D", "", str(got or ""))[-10:] == re.sub(r"\D", "", str(want or ""))[-10:]
    g, w = words(got), words(want)
    if not g or not w:
        return not g and not w
    if field in ("address", "description"):
        common = sum(min(g.count(x), w.count(x)) for x in set(w))
        if field == "address":
            # nearly the same words, either way round (commas and "Unit" vs "#" don't matter,
            # a missing city does)
            p, r = common / len(g), common / len(w)
            return common > 0 and 2 * p * r / (p + r) >= 0.85
        # most of the important words are there, and it didn't paste in half the page with them
        return common / len(w) >= 0.6 and len(g) <= max(40, 3 * len(w) + 8)
    if field == "company":          # "Blacksmith Fork Rentals LLC" is the same company
        legal = {"llc", "inc", "co", "corp", "ltd", "pllc", "lc"}
        return [x for x in g if x not in legal] == [x for x in w if x not in legal]
    if field == "customer":         # a middle initial or not, same person
        return [x for x in g if len(x) > 1] == [x for x in w if len(x) > 1]
    return g == w


def right(field, got, want):
    return any(close_enough(field, got, w) for w in (want if isinstance(want, list) else [want]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", help="the Ollama model to use (default: SP_MODEL, same as the website)")
    ap.add_argument("--mlx", metavar="ADAPTER_FOLDER", help="on the Mac: an adapter folder, or 'base' for the untrained model")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)      # so | tee shows each line as it happens

    if a.mlx:
        from training.score import mlx_asker
        print("Loading the model in MLX...")
        model.ask = mlx_asker(None if a.mlx == "base" else a.mlx)
        name = f"MLX {a.mlx}"
    else:
        if a.model:
            model.MODEL = a.model
        name = f"{model.MODEL} (Ollama)"

    answers = json.loads((PACK / "answers.json").read_text())
    print(f"\nScoring {name} on {len(answers)} PDFs\n")
    fields_right = fields_total = fully_right = broken = 0
    seconds = []
    for pdf_name, want in answers.items():
        start = time.time()
        try:
            result = parsers.parse_work_order(PACK / f"{pdf_name}.pdf")
            got, method, warnings = result["workOrder"], result["method"], result["warnings"]
        except parsers.NotAWorkOrder:
            got, method, warnings = None, "said it's not a work order", []
        except parsers.ModelUnavailable as e:
            if "JSON" not in str(e):
                raise SystemExit(f"\nStopped at {pdf_name}: {e}\nIs Ollama running, and is that model installed? (ollama list)")
            # the model answered, just not in the shape asked for. Counts as all wrong
            took = time.time() - start
            seconds.append(took)
            broken += 1
            fields_total += 1 if want.get("not_work_order") else len(FIELDS)
            print(f"{pdf_name:30} {took:5.1f}s  BROKEN ANSWER: {e}")
            continue
        took = time.time() - start
        seconds.append(took)
        reader = {"model": "AI", "keywords": "keywords", "catalyst": "Catalyst"}.get(method, method)

        if want.get("not_work_order"):
            ok = got is None
            fields_total += 1
            fields_right += ok
            fully_right += ok
            print(f"{pdf_name:30} {took:5.1f}s  {'RIGHT: said it is not a work order' if ok else 'WRONG: filled it in as a work order'}")
            continue
        if got is None:
            fields_total += len(FIELDS)
            print(f"{pdf_name:30} {took:5.1f}s  WRONG: said it's not a work order, but it is")
            continue
        misses = [f for f in FIELDS if not right(f, got.get(f), want.get(f))]
        fields_total += len(FIELDS)
        fields_right += len(FIELDS) - len(misses)
        fully_right += not misses
        print(f"{pdf_name:30} {took:5.1f}s  {reader:9} {'all right' if not misses else f'{len(misses)} wrong'}")
        for f in misses:
            w = want[f] if not isinstance(want[f], list) else " or ".join(repr(x) for x in want[f])
            print(f"      {f:11} got {got.get(f)!r}")
            print(f"      {'':11} wanted {w if isinstance(want[f], list) else repr(w)}")
        if any("page" in w.lower() for w in warnings):
            print(f"      (warned: {next(w for w in warnings if 'page' in w.lower())})")

    print(f"\nFields right: {fields_right}/{fields_total}   PDFs fully right: {fully_right}/{len(answers)}   "
          f"Broken answers: {broken}   Average {sum(seconds) / len(seconds):.1f}s a PDF")


if __name__ == "__main__":
    main()
