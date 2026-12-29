# Training our own work order reader

The AI fallback (`parsers/general/model.py`) runs a small model in Ollama on the Linux box. Out of the box, `qwen3.5:0.8b` got 42 of 49 fields right on the test PDFs. Its worst mistake was taking the management company's office address off the letterhead as the job address. The server can't catch that one, because the office address really is in the PDF.

This folder teaches that same 0.8b model to read work orders. Ollama stays as the thing that runs it. Training happens on the Mac with Apple's MLX (it only runs on Apple Silicon), then the result gets converted and loaded into Ollama on the box as `servicepilot-reader`.

Commands below run from `backend/` unless they say otherwise.

## 1. Training data

`make_data.py` makes up about 3,000 work orders and prints each one as a PDF in one of 12 layouts. The layouts copy what real property management software prints: label and value columns, ruled tables, web-form cards, dispatch tickets, spreadsheet exports, filled-in paper forms with checkboxes, vendor portal emails, plain emails from a property manager, and quick phone notes. About 30% get turned into crooked, noisy scans. It also makes blank forms and some PDFs that aren't work orders at all (leases, invoices, rental applications, newsletters, rent notices).

They're full of the things that trip a reader up: the office's address and phone in the letterhead, the vendor's name and number, PO numbers, owners, "Request Taken By", entry instructions, and "not an emergency" in emails.

Each PDF gets read back with the server's own code (`parsers/page.py`, plus Tesseract for scans). So the model trains on the same text it'll see for real, OCR mistakes and all. The answers only count what's actually in that text. If OCR mangled a phone number, the answer for it is blank, the same as what the server would keep.

On the Mac the data is already made, in `training/data/`. Only the test set goes in git (the rest is 15 MB and can be made again), so the box has that for scoring. To make it all again (needs Tesseract and poppler, which the box has):

```
.venv/bin/python -m training.make_data                         # about 20 minutes
.venv/bin/python -m training.make_data --count 100 --samples training/samples   # a quick look at some PDFs
```

None of the made-up names or companies match the ones in `tests/fixtures`, so those PDFs stay a fair test.

## 2. Train it (on the Mac)

Once: `brew install uv`. Then, in Terminal on the Mac itself:

```
bash backend/training/train.sh
```

To close the lid while it trains, use `bash backend/training/train.sh --lid-closed` and keep it plugged in. It asks for your Mac password once, keeps the Mac awake with the lid shut, and puts the normal sleep setting back when training ends, however it ends. If the Mac ever loses power in the middle, put it back yourself with `sudo pmset -a disablesleep 0`.

The first run sets up its own Python and downloads `Qwen/Qwen3.5-0.8B` (about 1.6 GB). That needs the internet. Training itself doesn't. Before it trains, it shows how one example looks to the model and checks the format lines up with how Ollama asks it. Training takes about 12 hours on a 16 GB MacBook.

It goes one example at a time and adds up the changes from every 4 into one update, so the 4,800 steps are 1,200 updates. (Four at a time ran a 16 GB MacBook Pro out of GPU memory, because Qwen scores its whole 250,000-word vocabulary for every token.)

Watch the `val` lines every 400 steps. The number should drop and then level off. If it climbs two checks in a row, it's starting to memorize the examples, and the copy saved at the lowest point is the better one. Every 400 steps a copy goes in `adapters/` (like `0002000_adapters.safetensors`).

Settings are in `lora_config.yaml`.

## 3. See if it helped (on the Mac)

```
training/.venv/bin/python -m training.score --mlx base --limit 80
training/.venv/bin/python -m training.score --mlx training/adapters --limit 80
training/.venv/bin/python -m training.score --compare mlx-base mlx-adapters
```

That's a field by field score on made-up work orders held back from training, plus the real PDFs if `data/meta/real.jsonl` exists (see step 5). Be a little skeptical of the made-up score: those come from the same generator the model trained on, so of course it does well. The real PDFs are the honest test.

## 4. Export it and load it on the box

On the Mac:

```
bash backend/training/export.sh                                     # or give it an earlier save
scp backend/training/servicepilot-reader.gguf marshallrust@marshallrust:~/
```

`export.sh` doesn't use MLX's own fuse command. MLX stores some Qwen3.5 weights in its own layout, and someone who converted MLX's fused Qwen3.5 got a model that wrote garbage. So `merge_lora.py` adds the trained changes into the original Hugging Face files instead, then llama.cpp converts that to an 8-bit GGUF (a bit under 1 GB). That merge was checked against real MLX on a small model built the same way as Qwen3.5. In full precision the outputs match to within 0.00001.

On the box:

```
bash ~/servicepilot/backend/training/install_model.sh ~/servicepilot-reader.gguf
```

It reuses the chat template and settings from Ollama's own `qwen3.5:0.8b` and only swaps in the new weights.

## 5. Score both on the box, then switch

```
cd ~/servicepilot/backend
.venv/bin/python -m training.score --prepare-real                  # once: the fixture PDFs as the real set
.venv/bin/python -m training.score --model qwen3.5:0.8b --limit 80
.venv/bin/python -m training.score --model servicepilot-reader --limit 80
.venv/bin/python -m training.score --compare qwen3.5:0.8b servicepilot-reader
```

`--prepare-real pdfs/` also adds real Catalyst PDFs, with their answers from the Catalyst reader. Those have tenants' details in them, so `real.jsonl` stays out of git.

If the trained one wins, set `SP_MODEL=servicepilot-reader` in `/etc/servicepilot.env` and `sudo systemctl restart servicepilot`. To go back, set it to `qwen3.5:0.8b` again.

## Round 2

Round 1 (December 2026) got 59 of 64 fields on the test pack (`test_pack/`) and went live. What it still got wrong, and what round 2 adds for each:

- Forwarded tenant emails: it missed the tenant and used the subject line as the description. New `forwarded_email` layout: a property manager's note on top, the tenant's own email quoted underneath, the manager's signature (with the office address) as a decoy.
- Work order numbers and descriptions in the subject line. New `subject_email` layout.
- A value glued to the next label ("4471 Date"). New `tight_inline` layout with labels packed close together, with and without colons. `model.py` also cuts a trailing label off now, as a backstop.
- Couples and several contacts (Tom & Ellen Vasquez, or a contacts table with an owner and an emergency contact). New `contacts_table` layout, plus "First and First Last" names everywhere.
- The city dropped from emails. Emails now often give just the street and city in a sentence.
- Long descriptions cut short. A quarter of all jobs now have a long, multi-sentence description, and tenants write in first person ("the kitchen sink is leaking again...").
- Vacant units (no tenant at all) and text message screenshots. New `vacant_turnover` and `text_thread` layouts, and a completion report as one more not-a-work-order.

The round 2 data is in `data/round2/` (about 12,000 examples, roughly half of them the new layouts). It's not in git.

On the Mac:

```
bash backend/training/train.sh --config lora_config_r2.yaml --lid-closed
```

It starts from round 1's adapter (`adapters/adapters.safetensors`) and saves into `adapters/round2/`, so round 1 stays put. The first `Val loss` line tells you it loaded round 1: well under 0.2 means it did, around 0.35 means it started from scratch (stop it with Ctrl+C, something's wrong).

Then score it against round 1 on both test sets, export it under its own name, and load it on the box next to round 1:

```
training/.venv/bin/python -m training.score --mlx training/adapters --data data/round2 --limit 120
training/.venv/bin/python -m training.score --mlx training/adapters/round2 --data data/round2 --limit 120
training/.venv/bin/python -m training.score --compare mlx-adapters_round2 mlx-round2_round2
training/.venv/bin/python training/test_pack/score_pack.py --mlx training/adapters/round2
bash backend/training/export.sh adapters/round2/adapters.safetensors servicepilot-reader-r2.gguf
```

On the box, `install_model.sh ~/servicepilot-reader-r2.gguf servicepilot-reader-r2`, then `score_pack.py --model servicepilot-reader-r2` and `--model servicepilot-reader`. Switch `SP_MODEL` only if round 2 wins.

### Mixing round 1 and round 2

Round 2 won on the test pack and the made-up set but slipped a little on the real PDFs. `blend.py` mixes the two adapters at a few strengths (none, 25%, 50%, 75% and all of round 2), scores every mix on the real PDFs, the test pack and 200 made-up examples, and names the best one. Nothing is retrained. About 40 minutes, lid open, from the backend folder:

```
training/.venv/bin/python -m training.blend
```

It prints the export command for the winner. The table and every miss go to `training/results/mixes.txt`. `--mixes 40 60` tries other strengths, and `--two adapters/round2/0001200_adapters.safetensors` mixes in an earlier save instead.

## Files

- `fake.py` - made-up people, addresses, companies, phone numbers and repair jobs
- `layouts.py` - the 18 work order layouts and 6 kinds of not-a-work-order
- `make_data.py` - builds the PDFs, reads them back, writes `data/{train,valid,test}.jsonl` and `data/meta/`
- `check_format.py` - run by `train.sh`, makes sure the examples match how Ollama asks
- `lora_config.yaml` - the training settings. `lora_config_r2.yaml` for round 2
- `train.sh`, `export.sh` - the Mac side
- `blend.py` - mixes two adapters and finds the best mix
- `merge_lora.py` - adds the adapter into the original weights (numpy only)
- `install_model.sh` - the box side
- `score.py` - the scorecard. `test_pack/` is 10 hand-made PDFs run through the whole reader (`test_pack/GUIDE.md`)
- `tests/test_training.py` - checks the merge math, the data and the scoring
