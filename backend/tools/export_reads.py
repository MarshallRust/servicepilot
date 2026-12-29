"""
Turns the PDFs people saved work orders from into real test and training examples, and shows
how often each reader gets each field right on real uploads.

On the box (the database settings are in /etc/servicepilot.env, which only root can read):
    cd ~/servicepilot/backend
    sudo sh -c 'set -a; . /etc/servicepilot.env; set +a; .venv/bin/python -m tools.export_reads'

It prints the scorecard, and writes two files into ~/servicepilot-reads/. Only you can read
them, since they have tenant names and phone numbers in them:
    real_test.jsonl    about 1 in 5, never trained on. Same layout as training/data/meta/real.jsonl,
                       so the scorecard can use it:
                       training/.venv/bin/python -m training.score --mlx training/adapters/round2 --real data/real/real_test.jsonl
    real_train.jsonl   the rest, for the next training round

To get them onto the Mac (from the Service Pilot v2 folder; git ignores that folder):
    mkdir -p backend/training/data/real
    scp 'marshallrust@marshallrust:servicepilot-reads/*' backend/training/data/real/

Only PDFs that someone saved a work order from count, since that's where the right answer
comes from. Catalyst's PDFs show up in the scorecard but not in the files: Catalyst has its
own exact reader, and the AI model never reads them.

Options:
    --out FOLDER     somewhere else to write the files
    --org ID         just one organization
"""
import argparse
import json
import os
from collections import defaultdict
from pathlib import Path

import envfile

envfile.load()            # backend/.env on the Mac. On the box the sudo line above sets things up

from sqlalchemy import select       # noqa: E402

from db import PdfRead, SessionLocal, describe       # noqa: E402
from reads import FIELDS             # noqa: E402

READERS = {"catalyst": "Catalyst", "keywords": "keywords", "model": "AI model", "": "couldn't read it"}


def default_out():
    """~/servicepilot-reads for whoever ran it, even through sudo."""
    user = os.environ.get("SUDO_USER")
    return Path(f"~{user}" if user else "~").expanduser() / "servicepilot-reads"


def _hand_back(path):
    """Files made through sudo belong to root. Give them to whoever ran it, readable only by them."""
    path.chmod(0o700 if path.is_dir() else 0o600)
    uid, gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
    if uid and gid:
        os.chown(path, int(uid), int(gid))


def example(r):
    return {"name": f"read-{r.id}", "text": r.page_text, "source": r.source,
            "expected": json.loads(r.final_fields), "split": r.split, "reader": r.method or "none",
            "outcome": r.outcome, "fixed": [f for f in r.changed.split(",") if f],
            "read": json.loads(r.read_fields), "model": r.model,
            "model_answer": json.loads(r.model_answer) if r.model_answer else None,
            "org": r.org_id, "saved": r.confirmed_at.isoformat() if r.confirmed_at else None}


def scorecard(rows):
    """How often each reader got each field right, meaning nobody had to fix it."""
    by_reader = defaultdict(list)
    for r in rows:
        by_reader[r.method or ""].append(r)
    lines = [f"{'reader':18} {'PDFs':>5}" + "".join(f"{f:>12}" for f in FIELDS) + f"{'all right':>11}"]
    for method in ("catalyst", "keywords", "model", ""):
        group = by_reader.get(method)
        if not group:
            continue
        fixed = [set(f for f in r.changed.split(",") if f) for r in group]
        n = len(group)
        cells = "".join(f"{sum(f not in x for x in fixed) / n:12.0%}" for f in FIELDS)
        lines.append(f"{READERS[method]:18} {n:5}{cells}{sum(not x for x in fixed) / n:11.0%}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=None, help="where to write the files (default ~/servicepilot-reads)")
    ap.add_argument("--org", type=int, help="just this organization")
    a = ap.parse_args()

    with SessionLocal() as db:
        q = select(PdfRead).order_by(PdfRead.id)
        if a.org:
            q = q.where(PdfRead.org_id == a.org)
        everything = db.scalars(q).all()
    saved = [r for r in everything if r.final_fields is not None]
    waiting = len(everything) - len(saved)

    print(f"Database: {describe()}")
    print(f"PDFs read: {len(everything)}. Saved as work orders: {len(saved)}. "
          f"Read but not saved (yet): {waiting}, those are deleted after two weeks")
    if not saved:
        print("\nNothing saved yet, so nothing to export. Upload some PDFs and save the work orders they fill in.")
        return
    print("\nHow often each reader got each field right on real uploads (nobody had to fix it):\n")
    print(scorecard(saved))

    usable = [r for r in saved if r.page_text]
    out = a.out or default_out()
    out.mkdir(parents=True, exist_ok=True)
    _hand_back(out)
    counts = {}
    for split in ("test", "train"):
        path = out / f"real_{split}.jsonl"
        rows = [example(r) for r in usable if r.split == split]
        with open(path, "w") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")
        _hand_back(path)
        counts[split] = len(rows)
    print(f"\nWrote {counts['test']} test and {counts['train']} training examples to {out}"
          + (f" ({len(saved) - len(usable)} Catalyst PDFs left out, the model never reads those)"
             if len(usable) < len(saved) else ""))


if __name__ == "__main__":
    main()
