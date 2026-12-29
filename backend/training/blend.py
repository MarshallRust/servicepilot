"""
Mixes two trained adapters (round 1 and round 2 by default) at a few different strengths,
scores every mix the same way, and says which one is best.

Run it on the Mac from ServicePilot's backend folder. It works without internet:
    training/.venv/bin/python -m training.blend

About 40 minutes for the default five mixes. Keep the lid open. It keeps the Mac from going to
sleep on its own while it runs.

What a mix is: round 2 started from round 1, so the two are close. A 30% mix behaves like
70% of round 1's changes to the model plus 30% of round 2's. That's done exactly, by stacking
both adapters side by side into one twice as wide (rank 32), with each half scaled by its share.
Nothing is retrained.

How each mix is scored, all with the same code the website uses:
    real PDFs   training/data/meta/real.jsonl, the real work orders (counts most, 40%)
    test pack   the 10 hand-made PDFs in training/test_pack (30%)
    made-up     the first 200 of round 2's held-out made-up examples (30%)

Other options:
    --mixes 0 40 60 100          which round 2 shares to try, in percent (default 0 25 50 75 100)
    --limit 300                  how many made-up examples per mix (default 200)
    --two adapters/round2/0001200_adapters.safetensors   mix in an earlier save instead
    --fresh                      score every mix again, even ones already scored

Mixes are saved in training/adapters/mixes/. If it gets stopped partway, run it again and it
picks up where it left off. The table and every miss go to training/results/mixes.txt.
"""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

from .merge_lora import read_safetensors, to_float32, write_safetensors

HERE = Path(__file__).resolve().parent
MIXES = HERE / "adapters" / "mixes"
RESULTS = HERE / "results"
WEIGHTS = {"real": 0.4, "pack": 0.3, "made_up": 0.3}


# ---------- making a mix ----------

def adapter_files(where):
    """A folder (uses its adapters.safetensors) or one saved file like 0001200_adapters.safetensors.
    The settings always come from adapter_config.json next to it."""
    p = Path(where)
    p = p if p.is_absolute() else HERE / p
    weights = p / "adapters.safetensors" if p.is_dir() else p
    config = weights.parent / "adapter_config.json"
    for f in (weights, config):
        if not f.exists():
            raise SystemExit(f"Can't find {f}")
    return weights, config


def blend(one, two, share, out_dir):
    """Writes an adapter that is (1 - share) of `one` plus `share` of `two`, exactly.
    LoRA adds scale * x @ A @ B to each layer. Stacking [A1 A2] and [(1-s) B1 ; s B2] gives
    scale * x @ ((1-s) A1 B1 + s A2 B2), which is the mix."""
    (w1, c1), (w2, c2) = adapter_files(one), adapter_files(two)
    cfg1, cfg2 = json.loads(c1.read_text()), json.loads(c2.read_text())
    s1, s2 = cfg1["lora_parameters"]["scale"], cfg2["lora_parameters"]["scale"]
    if s1 != s2:
        raise SystemExit(f"The two adapters use different scales ({s1} and {s2}), so they can't be mixed this way")
    t1, meta = read_safetensors(w1)
    t2, _ = read_safetensors(w2)
    if set(t1) != set(t2):
        raise SystemExit("The two adapters don't cover the same layers, so they can't be mixed")

    out, rank = {}, None
    for name in t1:
        a = to_float32(*t1[name])
        b = to_float32(*t2[name])
        if name.endswith("lora_a"):                  # (inputs, rank): side by side
            mixed = np.concatenate([a, b], axis=1)
            rank = mixed.shape[1]
        elif name.endswith("lora_b"):                # (rank, outputs): stacked, each scaled
            mixed = np.concatenate([(1 - share) * a, share * b], axis=0)
        else:
            raise SystemExit(f"Unexpected weight in the adapter: {name}")
        mixed = np.ascontiguousarray(mixed, np.float32)
        out[name] = ("F32", mixed.shape, mixed.tobytes())

    out_dir.mkdir(parents=True, exist_ok=True)
    write_safetensors(out_dir / "adapters.safetensors", out, meta)
    cfg = dict(cfg2)
    cfg["lora_parameters"] = dict(cfg2["lora_parameters"], rank=rank)
    cfg.pop("resume_adapter_file", None)
    cfg["mixed_from"] = {"one": str(one), "two": str(two), "share_of_two": share}
    (out_dir / "adapter_config.json").write_text(json.dumps(cfg, indent=4))
    return out_dir


def mix_folder(one, two, pct):
    """Where a mix lives. 0% and 100% are just the two adapters as they are."""
    if pct in (0, 100):
        weights, _ = adapter_files(one if pct == 0 else two)
        return weights.parent if weights.name == "adapters.safetensors" else _single(weights)
    out = MIXES / f"mix_{pct:03d}"
    if not (out / "adapters.safetensors").exists() or json.loads((out / "adapter_config.json").read_text()).get(
            "mixed_from") != {"one": str(one), "two": str(two), "share_of_two": pct / 100}:
        blend(one, two, pct / 100, out)
    return out


def _single(saved_file):
    """An earlier save (one file) used on its own: give it a folder MLX can load."""
    weights, config = adapter_files(saved_file)
    out = MIXES / ("save_" + weights.stem.split("_")[0])
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(weights, out / "adapters.safetensors")
    shutil.copy2(config, out / "adapter_config.json")
    return out


# ---------- scoring one adapter (runs in its own process, so each model is let go after) ----------

def load_score_pack():
    spec = importlib.util.spec_from_file_location("score_pack", HERE / "test_pack" / "score_pack.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def score_pack(ask):
    """The 10 test PDFs through the website's own parse_work_order, checked by score_pack's rules."""
    import parsers
    from parsers.general import model
    sp = load_score_pack()
    model.ask = ask
    answers = json.loads((sp.PACK / "answers.json").read_text())
    right = total = whole = broken = 0
    misses = []
    for pdf_name, want in answers.items():
        try:
            got = parsers.parse_work_order(sp.PACK / f"{pdf_name}.pdf")["workOrder"]
        except parsers.NotAWorkOrder:
            got = None
        except parsers.ModelUnavailable as e:
            if "JSON" not in str(e):
                raise
            got, broken = {}, broken + 1
        if want.get("not_work_order"):
            total += 1
            right += got is None
            whole += got is None
            if got is not None:
                misses.append({"name": pdf_name, "field": "not a work order", "got": "filled it in", "want": "nothing"})
            continue
        total += len(sp.FIELDS)
        if got is None:
            misses.append({"name": pdf_name, "field": "everything", "got": "said it's not a work order", "want": ""})
            continue
        wrong = [f for f in sp.FIELDS if not sp.right(f, got.get(f), want.get(f))]
        right += len(sp.FIELDS) - len(wrong)
        whole += not wrong
        misses += [{"name": pdf_name, "field": f, "got": got.get(f), "want": want.get(f)} for f in wrong]
        print(f"\r  test pack: {pdf_name[:2]}/{len(answers)}", end="", flush=True)
    print()
    return {"right": right, "total": total, "whole": whole, "n": len(answers), "broken": broken, "misses": misses}


def score_one(ask, limit):
    from . import score
    made_up = score.load(HERE / "data" / "round2" / "meta" / "test.jsonl", limit)
    real = score.load(score.META / "real.jsonl", None)
    return {"made_up": score.score_made_up(ask, made_up) if made_up else None,
            "real": score.score_real(ask, real) if real else None,
            "pack": score_pack(ask)}


def overall(res):
    """One number per mix: the share of fields right on each test, weighted (real PDFs count most)."""
    parts = {}
    if res.get("real"):
        parts["real"] = sum(res["real"]["fields"].values()) / len(res["real"]["fields"])
    if res.get("pack"):
        parts["pack"] = res["pack"]["right"] / res["pack"]["total"]
    if res.get("made_up"):
        parts["made_up"] = sum(res["made_up"]["fields"].values()) / len(res["made_up"]["fields"])
    weight = sum(WEIGHTS[k] for k in parts)
    return parts, (sum(WEIGHTS[k] * v for k, v in parts.items()) / weight if weight else 0.0)


# ---------- the report ----------

def label(pct):
    return {0: "round 1", 100: "round 2"}.get(pct, f"{pct}% round 2")


def report(runs, limit, one, two):
    lines = []
    out = lines.append
    out(f"{'mix':16} {'real PDFs':>10} {'all right':>10} {'test pack':>10} {'made-up':>9} {'broken':>7} {'overall':>8}")
    for pct, res in runs:
        parts, score = overall(res)
        real, pack, made = res.get("real"), res["pack"], res.get("made_up")
        broken = pack["broken"] + (made["broken_answers"] if made else 0)
        whole = f"{round(real['all_right'] * real['n'])}/{real['n']}" if real else "-"
        pack_right = f"{pack['right']}/{pack['total']}"
        out(f"{label(pct):16} {parts.get('real', 0):10.1%} {whole:>10} {pack_right:>10} "
            f"{parts.get('made_up', 0):9.1%} {broken:7} {score:8.1%}")
    best_pct, best = max(runs, key=lambda r: (overall(r[1])[1], overall(r[1])[0].get("real", 0)))
    out("")
    out("Real PDFs and made-up are the average share of fields right. All right is real PDFs with every")
    out(f"field right. Made-up is round 2's first {limit} held-out examples. Overall weights real PDFs 40%,")
    out("the test pack 30% and made-up 30%.")
    out("")
    out(f"Best: {label(best_pct)}")
    if best_pct == 0:
        out("That's the round 1 model already on the box, so there's nothing new to export.")
    else:
        folder = mix_folder(one, two, best_pct).relative_to(HERE)
        name = "servicepilot-reader-r2" if best_pct == 100 else f"servicepilot-reader-mix{best_pct}"
        out("Export it (from the Service Pilot v2 folder):")
        out(f"  bash backend/training/export.sh {folder}/adapters.safetensors {name}.gguf")
    return "\n".join(lines), best_pct


def misses_text(runs):
    lines = []
    for pct, res in runs:
        lines.append(f"\n===== {label(pct)}")
        for part, title in (("real", "real PDFs"), ("pack", "test pack")):
            r = res.get(part)
            if not r:
                continue
            lines.append(f"  {title}: {len(r['misses'])} wrong")
            for m in r["misses"]:
                lines.append(f"    {str(m['name'])[:30]:30} {m['field']:12} got {m['got']!r}   wanted {m['want']!r}")
    return "\n".join(lines)


# ---------- running it ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--one", default="adapters", help="the first adapter (default: round 1, adapters/)")
    ap.add_argument("--two", default="adapters/round2", help="the second adapter (default: round 2, adapters/round2/)")
    ap.add_argument("--mixes", nargs="+", type=int, default=[0, 25, 50, 75, 100], metavar="PERCENT",
                    help="how much of the second adapter, in percent")
    ap.add_argument("--limit", type=int, default=200, help="made-up examples per mix (default 200)")
    ap.add_argument("--fresh", action="store_true", help="score every mix again")
    ap.add_argument("--score-one", metavar="FOLDER", help=argparse.SUPPRESS)
    ap.add_argument("--save-to", metavar="FILE", help=argparse.SUPPRESS)
    a = ap.parse_args()

    if a.score_one:                                   # the child process: score one adapter, save, exit
        from .score import mlx_asker
        res = score_one(mlx_asker(a.score_one), a.limit)
        Path(a.save_to).write_text(json.dumps(res, indent=1))
        return

    if any(not 0 <= p <= 100 for p in a.mixes):
        raise SystemExit("Mixes are percentages from 0 to 100")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")      # everything it needs is already on the Mac
    os.environ["PYTHONUNBUFFERED"] = "1"
    if shutil.which("caffeinate"):                    # macOS: don't doze off partway through
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    RESULTS.mkdir(exist_ok=True)

    runs = []
    for i, pct in enumerate(sorted(set(a.mixes)), 1):
        folder = mix_folder(a.one, a.two, pct)
        saved = RESULTS / f"mix_{pct:03d}.json"
        stamp = {"one": a.one, "two": a.two, "limit": a.limit}
        if saved.exists() and not a.fresh:
            old = json.loads(saved.read_text())
            if old.get("stamp") == stamp:
                print(f"== {i} of {len(set(a.mixes))}: {label(pct)}, already scored")
                runs.append((pct, old["result"]))
                continue
        print(f"\n== {i} of {len(set(a.mixes))}: {label(pct)} ({folder.relative_to(HERE)})")
        tmp = RESULTS / f"mix_{pct:03d}.partial.json"
        done = subprocess.run([sys.executable, "-m", "training.blend", "--score-one", str(folder),
                               "--save-to", str(tmp), "--limit", str(a.limit)])
        if done.returncode != 0:
            raise SystemExit(f"Scoring {label(pct)} stopped with an error (above). Run this again to pick up from here.")
        res = json.loads(tmp.read_text())
        tmp.unlink()
        saved.write_text(json.dumps({"stamp": stamp, "result": res}, indent=1))
        runs.append((pct, res))
        parts, score = overall(res)
        print(f"   real PDFs {parts.get('real', 0):.1%}, test pack {res['pack']['right']}/{res['pack']['total']}, "
              f"made-up {parts.get('made_up', 0):.1%}, overall {score:.1%}")

    table, best = report(runs, a.limit, a.one, a.two)
    print("\n" + table)
    (RESULTS / "mixes.txt").write_text(table + "\n\nEvery miss:" + misses_text(runs) + "\n")
    print(f"\nThe table and every miss are in {RESULTS / 'mixes.txt'}")


if __name__ == "__main__":
    main()
