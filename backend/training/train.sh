#!/usr/bin/env bash
# Trains the work order reader on this Mac. Run it in Terminal on the Mac itself, not the Linux
# box: MLX only runs on Apple Silicon.
#
#     bash backend/training/train.sh
#     bash backend/training/train.sh --lid-closed    # keeps going with the lid shut (plug it in)
#     bash backend/training/train.sh --config lora_config_r2.yaml --lid-closed    # round 2
#
# First run sets up its own Python in backend/training/.venv and downloads the base model
# (about 1.6 GB). That part needs the internet, training itself doesn't. Training then takes
# about 12 hours on a 16 GB MacBook (4,800 steps at about 9 seconds each).
# It's safe to stop with Ctrl+C: every 400 steps a copy of the adapter is saved in adapters/.
set -euo pipefail
cd "$(dirname "$0")"
LID_CLOSED=0
CONFIG=lora_config.yaml
while [ $# -gt 0 ]; do
  case "$1" in
    --lid-closed) LID_CLOSED=1 ;;
    --config) CONFIG="${2:?--config needs a file name, like lora_config_r2.yaml}"; shift ;;
    *) echo "Don't know $1. Use --lid-closed and/or --config FILE"; exit 1 ;;
  esac
  shift
done
[ -f "$CONFIG" ] || { echo "No config file called $CONFIG in backend/training"; exit 1; }
# Reads a setting out of the config without needing Python yet. "data: data/round2" -> data/round2
setting() { sed -n "s/^$1:[[:space:]]*//p" "$CONFIG" | head -1; }
DATA=$(setting data)
ADAPTERS=$(setting adapter_path)
RESUME=$(setting resume_adapter_file)

if [ "$(uname -s)-$(uname -m)" != "Darwin-arm64" ]; then
  echo "This has to run on an Apple Silicon Mac (MLX doesn't run anywhere else)."
  exit 1
fi
command -v uv >/dev/null || { echo "Needs uv first: brew install uv"; exit 1; }
[ -s "$DATA/train.jsonl" ] || { echo "No training data in backend/training/$DATA yet. See README.md."; exit 1; }
if [ -n "$RESUME" ] && [ ! -f "$RESUME" ]; then
  echo "$CONFIG starts from the adapter in $RESUME, but that file isn't there. See README.md."
  exit 1
fi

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

echo "Settings: $CONFIG"
echo "Examples: $(wc -l < "$DATA/train.jsonl") to train on, $(wc -l < "$DATA/valid.jsonl") to check against"
[ -n "$RESUME" ] && echo "Starting from the adapter in $RESUME"
.venv/bin/python check_format.py "$CONFIG"
echo
.venv/bin/mlx_lm.lora -c "$CONFIG"

echo
echo "Done. The adapter is in backend/training/$ADAPTERS/."
if [ "$LID_CLOSED" = 1 ]; then
  echo "Sleep with the lid shut turns back on in a few seconds."
fi
echo "Score it before exporting (from the backend folder):"
echo "  training/.venv/bin/python -m training.score --mlx training/$ADAPTERS --data $DATA --limit 80"
