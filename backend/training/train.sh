#!/usr/bin/env bash
# Trains the work order reader on this Mac. Run it in Terminal on the Mac itself, not the Linux
# box: MLX only runs on Apple Silicon.
#
#     bash backend/training/train.sh
#     bash backend/training/train.sh --lid-closed    # keeps going with the lid shut (plug it in)
#
# First run sets up its own Python in backend/training/.venv and downloads the base model
# (about 1.6 GB). That part needs the internet, training itself doesn't. Training then takes
# somewhere around 30 to 90 minutes depending on the Mac.
# It's safe to stop with Ctrl+C: every 400 steps a copy of the adapter is saved in adapters/.
set -euo pipefail
cd "$(dirname "$0")"
LID_CLOSED=0
[ "${1:-}" = "--lid-closed" ] && LID_CLOSED=1

if [ "$(uname -s)-$(uname -m)" != "Darwin-arm64" ]; then
  echo "This has to run on an Apple Silicon Mac (MLX doesn't run anywhere else)."
  exit 1
fi
command -v uv >/dev/null || { echo "Needs uv first: brew install uv"; exit 1; }
[ -s data/train.jsonl ] || { echo "No training data in backend/training/data yet. See README.md, step 1."; exit 1; }

if [ ! -x .venv/bin/mlx_lm.lora ]; then
  echo "Setting up Python for training in backend/training/.venv ..."
  uv venv --python 3.12 .venv
  # mlx-lm is pinned because merge_lora.py was tested against this version's adapter files.
  # The PDF packages are only so score.py can import the server's reader code
  uv pip install --python .venv/bin/python "mlx-lm[train]==0.32.2" pdfplumber pdf2image pytesseract pillow numpy
fi

if [ "$LID_CLOSED" = 1 ]; then
  # A MacBook sleeps when the lid shuts, even with caffeinate. pmset's disablesleep stops that.
  # A small root process watches this script and turns sleep back on the moment it ends, however
  # it ends (done, error, Ctrl+C, Terminal closed), so the Mac doesn't stay awake in a backpack
  echo "Keeping the Mac awake with the lid shut until training stops. It asks for your Mac password once."
  sudo pmset -a disablesleep 1
  sudo nohup sh -c "while kill -0 $$ 2>/dev/null; do sleep 15; done; pmset -a disablesleep 0" >/dev/null 2>&1 &
  pmset -g | grep -qi "sleepdisabled.*1" && echo "OK: it'll stay awake with the lid shut. Keep it plugged in and out of any bag."
fi

echo "Examples: $(wc -l < data/train.jsonl) to train on, $(wc -l < data/valid.jsonl) to check against"
.venv/bin/python check_format.py
echo
.venv/bin/mlx_lm.lora -c lora_config.yaml

echo
echo "Done. The adapter is in backend/training/adapters/."
if [ "$LID_CLOSED" = 1 ]; then
  echo "Sleep with the lid shut turns back on in a few seconds."
fi
echo "Score it before exporting (from the backend folder):"
echo "  training/.venv/bin/python -m training.score --mlx training/adapters --limit 80"
