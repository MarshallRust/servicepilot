"""
Runs every made-up work order through the real model and shows how it did. Run it on
the server after installing Ollama, so you know the model works before trusting it:

    cd ~/servicepilot/backend
    .venv/bin/python -m tests.try_model

It skips the keyword reader and sends every PDF straight to the model, so it's a fair
test of the model by itself. Each field gets a check or the wrong answer. It also shows
how long each one took, which is about what an upload will take.
"""
import json
import time
from pathlib import Path

from parsers.general import model
from parsers.page import layout_text, load
from tests.test_general import EXPECTED, FIELDS, check

FIXTURES = Path(__file__).parent / "fixtures"


def main():
    print(f"Model: {model.MODEL} at {model.OLLAMA_URL}\n")
    total = wrong = 0
    for name, exp in EXPECTED.items():
        page = load(FIXTURES / f"{name}.pdf")
        started = time.time()
        try:
            fields, is_wo, warnings = model.extract(layout_text(page), page["source"])
        except model.ModelUnavailable as e:
            print(f"Stopped: {e}")
            return
        took = time.time() - started
        if exp.get("blank"):
            empty = not any(fields[k] for k in ("customer", "phone", "address", "description"))
            print(f"{name:18} {took:5.1f}s  {'OK, nothing filled in' if empty or not is_wo else 'WRONG, made things up: ' + json.dumps(fields)}")
            continue
        # The website throws the whole answer away when the model says it isn't a work order,
        # so that counts as every field wrong
        bad = check(exp, fields) if is_wo else [f"WRONG, said it isn't a work order ({f})" for f in FIELDS]
        total += len(FIELDS)
        wrong += len(bad)
        print(f"{name:18} {took:5.1f}s  {'all fields right' if not bad else ''}")
        for b in bad + [f"(warning) {w}" for w in warnings]:
            print(f"{'':26}{b}")
    if total:
        print(f"\n{total - wrong}/{total} fields right")


if __name__ == "__main__":
    main()
