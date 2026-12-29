#!/usr/bin/env bash
# Turns the trained adapter into one GGUF file that Ollama on the box can load. Run on the Mac,
# after train.sh:
#
#     bash backend/training/export.sh                         # uses adapters/adapters.safetensors
#     bash backend/training/export.sh adapters/0000800_adapters.safetensors   # an earlier save
#     bash backend/training/export.sh adapters/round2/adapters.safetensors servicepilot-reader-r2.gguf
#
# 1. merge_lora.py adds the adapter to the original Hugging Face weights. Not mlx_lm.fuse:
#    that saves MLX's rearranged Qwen3.5 weights, and the GGUF made from them writes garbage
#    (merge_lora.py explains)
# 2. llama.cpp's converter writes servicepilot-reader.gguf, 8-bit, a bit under 1 GB
set -euo pipefail
cd "$(dirname "$0")"
[ -x .venv/bin/python ] || { echo "Run train.sh first"; exit 1; }

PICK="${1:-adapters/adapters.safetensors}"
OUT="${2:-servicepilot-reader.gguf}"
[ -f "$PICK" ] || { echo "No adapter at $PICK"; exit 1; }
# merge_lora.py wants a folder with adapters.safetensors and adapter_config.json in it
rm -rf export_adapter && mkdir export_adapter
cp "$PICK" export_adapter/adapters.safetensors
cp "$(dirname "$PICK")/adapter_config.json" export_adapter/

MODEL_ID=$(.venv/bin/python -c "import yaml; print(yaml.safe_load(open('lora_config.yaml'))['model'])")
HF_DIR=$(.venv/bin/python -c "from huggingface_hub import snapshot_download; print(snapshot_download('$MODEL_ID'))")
echo "Original weights: $HF_DIR"
rm -rf merged
.venv/bin/python merge_lora.py "$HF_DIR" export_adapter merged

if [ ! -d llama.cpp ]; then
  git clone --depth 1 https://github.com/ggml-org/llama.cpp
fi
if [ ! -x .venv-convert/bin/python ]; then
  echo "Setting up llama.cpp's converter in backend/training/.venv-convert ..."
  uv venv --python 3.12 .venv-convert
  uv pip install --python .venv-convert/bin/python -r llama.cpp/requirements/requirements-convert_hf_to_gguf.txt
fi
.venv-convert/bin/python llama.cpp/convert_hf_to_gguf.py merged --outtype q8_0 --outfile "$OUT"
rm -rf export_adapter

echo
ls -lh "$OUT"
echo "Next, copy it to the box and load it into Ollama there:"
echo "  scp backend/training/$OUT marshallrust@marshallrust:~/"
echo "  (then on the box) bash ~/servicepilot/backend/training/install_model.sh ~/$OUT ${OUT%.gguf}"
