#!/usr/bin/env bash
# Loads the trained model into Ollama on the box, as servicepilot-reader.
#
#     bash ~/servicepilot/backend/training/install_model.sh ~/servicepilot-reader.gguf
#
# It copies the chat template and settings from Ollama's own qwen3.5:0.8b and only swaps in the
# trained weights, so it gets asked exactly the way the base model does. This doesn't switch
# the website over. Score it first (README.md, step 4), then set SP_MODEL.
set -euo pipefail
GGUF=$(realpath "${1:?Give it the .gguf file from export.sh}")
NAME="${2:-servicepilot-reader}"
[ -f "$GGUF" ] || { echo "No file at $GGUF"; exit 1; }

ollama show qwen3.5:0.8b >/dev/null 2>&1 || ollama pull qwen3.5:0.8b

DIR=$(mktemp -d)
trap 'rm -rf "$DIR"' EXIT
{
  echo "FROM $GGUF"
  # Everything but the base model's own weights (and its image reader, which this doesn't use)
  ollama show --modelfile qwen3.5:0.8b | grep -v -E '^(FROM|#) '
} > "$DIR/Modelfile"
echo "Modelfile:"
grep -v -E '^\s*$' "$DIR/Modelfile" | grep -E '^[A-Z]+ ' | cut -c1-100
ollama create "$NAME" -f "$DIR/Modelfile"

echo
echo "Quick check, it should answer with JSON:"
curl -s http://127.0.0.1:11434/api/chat -d "{\"model\": \"$NAME\", \"stream\": false, \"think\": false, \"format\": \"json\",
  \"messages\": [{\"role\": \"user\", \"content\": \"Work order text:\\n<<<\\nWO 5521. Tenant Jo Park 435-555-0101, 12 Elm St, Logan UT. Toilet leaks.\\n>>>\"}]}" \
  | python3 -c "import json, sys; print(json.load(sys.stdin)['message']['content'])"
echo
echo "Installed as $NAME. Next, score it against the base model (README.md, step 4)."
