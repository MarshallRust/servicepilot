# ServicePilot: testing and switching to the trained model

## What happened so far

ServicePilot reads uploaded work order PDFs three ways. Catalyst's PDFs get their own exact reader. Forms with clear labels ("Tenant:", "Address:") get the keyword reader. Everything else goes to a small AI model, `qwen3.5:0.8b`, which runs on the Linux box through Ollama.

Out of the box that model got 42 of 49 fields right on the test PDFs. Its worst mistake was giving the management company's office address as the job address.

So we trained our own version of it on your Mac, using 2,949 made-up work orders. What training produced is an "adapter": a 43 MB file of changes to the model, in `backend/training/adapters/`. Nothing on the website uses it yet.

What's left:

1. Check that training finished.
2. Test the trained model against the untrained one, on your Mac. No internet needed.
3. Convert it into a file Ollama can run. Needs internet.
4. Load it on the box, test it there, and switch the website over.

## The test pack

These 10 PDFs are new. They were written by hand in different styles from the training data, so the model has never seen anything laid out like them. Each one aims at a specific mistake:

| PDF | What it checks |
|---|---|
| 01_forwarded_email | The office's address is in one email signature, the job is in the tenant's email below it |
| 02_portal_assignment | Lots of fields, plus the office's, vendor's and creator's phone numbers as decoys |
| 03_scanned_no_heat | A crooked, grainy scan. "EMERGENCY" has to come out as urgent |
| 04_vacant_turnover | No tenant (vacant unit). The owner's phone is a decoy, so tenant and phone should be blank |
| 05_text_thread | A screenshot of text messages. No work order number yet |
| 06_invoice_not_a_work_order | An invoice. It should be rejected as not a work order |
| 07_commercial_two_pages | A business suite. The business name is a decoy. Should warn that page 2 wasn't read |
| 08_not_an_emergency_email | "Not an emergency" must not become urgent |
| 09_paper_form_scan | A scanned paper form with checkboxes. Routine is checked, so normal |
| 10_dispatch_scan | Small print, scanned. Bill To is the office's PO box, not the job |

`answers.json` has the right answers. `score_pack.py` runs all 10 through the same code the website uses and checks every field.

Two misses aren't the AI's fault, so don't count them against either model:

- **03 address:** the keyword reader handles that PDF alone and drops the city, because it's on its own line. Both models will miss it. The best realistic score is 63 of 64.
- **09 priority:** if a model leaves the priority blank, the keyword reader fills in "urgent". It sees the word Emergency and misses that the X is next to Routine. A model that answers "normal" gets it right.

I'll fix both in the keyword reader next time I can reach your Mac.

---

## Part 1: on the Mac, no internet needed

### Step 1. The pack

It lives in `backend/training/test_pack/` in the project: 10 PDFs, `answers.json`, `score_pack.py` and this guide. It's in git (everything in it is made up), so the box gets it with `git pull`.

### Step 2. Check that training finished

If the Terminal window it ran in is still open, scroll to the bottom. You want to see:

```
Done. The adapter is in backend/training/adapters/.
```

If the window is gone, open Terminal and run:

```
cd "/Users/marshallrust/Project_Files/A folder of stuff I want to build for klint/Service Pilot v2/backend/training"
ls adapters
```

- **`0004800_adapters.safetensors` is in the list:** it finished. Go to step 3.
- **The highest number is lower, like `0002800_...`:** it stopped early, probably because the Mac slept or Terminal closed. That's fine. Use the highest one. Do step 3b with that number.
- **No `adapters` folder, or only `adapter_config.json`:** it never saved anything. Stop here. Nothing to deploy yet.

### Step 3. Look at the val numbers

These are lines in the training output like `2000   val 0.012`. Each `val` is the model's score on 148 examples it never trained on. Lower is better. If you can still see them, write down each step and its val.

- **The val numbers went down, then stayed about flat or kept going down:** use the final adapter. Skip step 3b.
- **They went down to a low point, then rose for 2 or more checks in a row:** the model started memorizing the training examples. Note the step with the lowest val (say 2000) and do step 3b with it.
- **Any val says `nan`:** training broke. Stop. Nothing to deploy.
- **You can't see them anymore:** use the final adapter.

### Step 3b. Only if you're using an earlier save

Replace 2000 with your step number:

```
cd "/Users/marshallrust/Project_Files/A folder of stuff I want to build for klint/Service Pilot v2/backend/training"
mkdir -p adapters/pick
cp adapters/adapter_config.json adapters/pick/
cp adapters/0002000_adapters.safetensors adapters/pick/adapters.safetensors
```

From here on, wherever this guide says `training/adapters`, type `training/adapters/pick` instead, and `mlx-pick` instead of `mlx-adapters`.

### Step 4. Test untrained vs trained on the Mac

Go to the backend folder:

```
cd "/Users/marshallrust/Project_Files/A folder of stuff I want to build for klint/Service Pilot v2/backend"
```

The test pack, untrained model first, then trained. Each takes a few minutes. `tee` also saves the output to a file on your Desktop:

```
HF_HUB_OFFLINE=1 training/.venv/bin/python training/test_pack/score_pack.py --mlx base | tee ~/Desktop/pack-base.txt
HF_HUB_OFFLINE=1 training/.venv/bin/python training/test_pack/score_pack.py --mlx training/adapters | tee ~/Desktop/pack-trained.txt
```

Each PDF gets a line like `01_forwarded_email   2.1s  AI   all right`, or `1 wrong` followed by what it got and what it should have been. The last line is the summary, like `Fields right: 58/64   PDFs fully right: 7/10`.

Then the bigger scorecard: 80 made-up work orders held back from training, plus 13 real PDFs, including 5 of your Catalyst ones. That's about 5 to 10 minutes each:

```
HF_HUB_OFFLINE=1 training/.venv/bin/python -m training.score --mlx base --limit 80 | tee ~/Desktop/score-base.txt
HF_HUB_OFFLINE=1 training/.venv/bin/python -m training.score --mlx training/adapters --limit 80 | tee ~/Desktop/score-trained.txt
training/.venv/bin/python -m training.score --compare mlx-base mlx-adapters | tee ~/Desktop/compare.txt
```

The compare shows a percentage per field, side by side. The "real PDFs" section is the one that matters. The "made-up test set" will always flatter the trained model, because it comes from the same generator it trained on.

**What to do with the results:**

- **The trained model beats the untrained one on the test pack and on the real PDFs:** good. Do Part 2 when you have internet.
- **It's better on the made-up set but not on the real PDFs or the pack:** it learned my made-up layouts instead of work orders in general. Don't deploy. Keep the Desktop files for me, and we'll fix the training data.
- **It scores badly overall** (under about 40 of 64 on the pack), or the scorecard shows a lot of "broken answers": something went wrong in training. Don't deploy. Keep the files.
- **Error `Run this from ServicePilot's backend folder`:** you're in the wrong folder. Do the `cd` above again.
- **Error mentioning `LocalEntryNotFoundError` or "offline":** the base model isn't on the Mac. That shouldn't happen after training. Once you have internet, run the same command without `HF_HUB_OFFLINE=1 `.
- **Error mentioning `tesseract` or `pdftoppm`:** the Mac can't read the 4 scanned PDFs. With internet, run `brew install poppler tesseract` and try again.

---

## Part 2: with internet

### Step 5. Push the leftover changes (Mac)

A few small changes from training day aren't committed yet: the lower-memory settings and the lid-closed option.

```
cd "/Users/marshallrust/Project_Files/A folder of stuff I want to build for klint/Service Pilot v2"
git status
```

You should see four changed files, all in `backend/training`: `README.md`, `train.sh`, `lora_config.yaml` and `export.sh`. Nothing else should be listed. The training data and the adapter are kept out of git on purpose. Then:

```
git add -A && git commit -m "Lower-memory training settings, lid-closed option" && git push
```

### Step 6. Convert the model for Ollama (Mac, about 10 to 20 minutes the first time)

```
cd "/Users/marshallrust/Project_Files/A folder of stuff I want to build for klint/Service Pilot v2"
bash backend/training/export.sh
```

If you used an earlier save, give it that file instead: `bash backend/training/export.sh adapters/0002000_adapters.safetensors`.

What you'll see, in order:

1. `Original weights: /Users/marshallrust/.cache/huggingface/...`
2. `Merged ___ adapted weights into merged (biggest change: _%)`. This is the step I built to avoid the known MLX-to-Ollama bug.
3. It downloads llama.cpp and installs its converter. This is the slow, big part the first time.
4. A long list of the model's pieces being written, ending with something like `Model successfully exported to servicepilot-reader.gguf`.
5. A line showing `servicepilot-reader.gguf` at about 800 MB to 1 GB.

If it goes wrong:

- **`Couldn't find the Hugging Face weight for ...`:** stop. Save the output for me. Nothing to deploy.
- **The converter says the model type isn't supported** (`Qwen3_5ForConditionalGeneration`): llama.cpp can't convert it. Stop. Save the output.
- **Any other error:** save the whole Terminal output (Cmd+A, Cmd+C, paste into a note) and stop.

### Step 7. Copy the model to the box (Mac)

Use the same address you use with `ssh`. It's probably `marshallrust@marshallrust`:

```
cd "/Users/marshallrust/Project_Files/A folder of stuff I want to build for klint/Service Pilot v2"
scp backend/training/servicepilot-reader.gguf marshallrust@marshallrust:~/
```

It takes a minute or two. The test pack doesn't need copying, it comes along with `git pull` in step 8.

### Step 8. Load it into Ollama (box)

SSH into the box, then:

```
cd ~/servicepilot && git pull
bash backend/training/install_model.sh ~/servicepilot-reader.gguf
```

What you'll see: a short `Modelfile:` list, then Ollama's progress ending in `success`, then:

```
Quick check, it should answer with JSON:
{"is_work_order": true, "work_order_number": "5521", ...
```

- **A line starting with `{` with sensible values (Jo Park, 12 Elm St):** good. Go to step 9.
- **Garbage, repeated words, or nothing:** the conversion broke. Run `ollama rm servicepilot-reader` and stop. The website keeps using the old model, so nothing is broken.
- **`ollama create` errors with something like "unsupported architecture":** update Ollama with `curl -fsSL https://ollama.com/install.sh | sh`, then run the install line again. If it still fails, stop.

### Step 9. Test both models on the box (this is through Ollama, exactly what the website does)

```
cd ~/servicepilot/backend
.venv/bin/python training/test_pack/score_pack.py --model qwen3.5:0.8b | tee ~/pack-base.txt
.venv/bin/python training/test_pack/score_pack.py --model servicepilot-reader | tee ~/pack-trained.txt
```

About a minute each, roughly 3 to 5 seconds a PDF. Then the bigger scorecard. The first line is only needed once:

```
.venv/bin/python -m training.score --prepare-real
.venv/bin/python -m training.score --model qwen3.5:0.8b --limit 80
.venv/bin/python -m training.score --model servicepilot-reader --limit 80
.venv/bin/python -m training.score --compare qwen3.5:0.8b servicepilot-reader
```

About 5 to 10 minutes each. The box's real-PDF set is just the 8 hand-made ones, since your Catalyst PDFs stay on the Mac.

**What to do with the results:**

- **`servicepilot-reader` scores about the same here as the trained model did on the Mac** (within a field or two on the pack), **and beats `qwen3.5:0.8b`:** go to step 10.
- **It did well on the Mac but much worse here:** something was lost in the conversion. Don't switch. Keep the output.
- **It's not better than `qwen3.5:0.8b`:** don't switch. Nothing changes on the website.

### Step 10. Switch the website to the trained model (box)

```
sudo nano /etc/servicepilot.env
```

Change the line `SP_MODEL=qwen3.5:0.8b` to `SP_MODEL=servicepilot-reader`. Save with Ctrl+O, Enter, then exit with Ctrl+X. Then:

```
sudo systemctl restart servicepilot
systemctl status servicepilot --no-pager | head -5
```

You want `active (running)`.

Last check in a browser: open https://marshallrust.tail6de386.ts.net:8443, start a new work order, and upload `01_forwarded_email.pdf` from `backend/training/test_pack` on your Mac.

- The yellow note should say **Read by the AI model (servicepilot-reader)**.
- The address should be **1187 E 1500 N Apt 3**, not the office's 55 W 1400 N.
- Don't hit Save. It's a test, and Save would put it in your real work orders.

### To undo it any time

Put `SP_MODEL=qwen3.5:0.8b` back in `/etc/servicepilot.env`, then run `sudo systemctl restart servicepilot`.
