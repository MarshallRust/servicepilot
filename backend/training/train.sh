#!/usr/bin/env bash
# Trains the work order reader on this Mac. Run it in Terminal on the Mac itself, not the Linux
# box: MLX only runs on Apple Silicon.
#
#     bash backend/training/train.sh
#
# First run sets up its own Python in backend/training/.venv and downloads the base model
# (about 1.6 GB). Training then takes somewhere around 30 to 90 minutes depending on the Mac.
# It's safe to stop with Ctrl+C: every 100 steps a copy of the adapter is saved in adapters/.
set -euo pipefail
cd "$(dirname "$0")"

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

echo "Examples: $(wc -l < data/train.jsonl) to train on, $(wc -l < data/valid.jsonl) to check against"
.venv/bin/python check_format.py
echo
.venv/bin/mlx_lm.lora -c lora_config.yaml

echo
echo "Done. The adapter is in backend/training/adapters/."
echo "Score it before exporting (from the backend folder):"
echo "  training/.venv/bin/python -m training.score --mlx training/adapters --limit 80"
