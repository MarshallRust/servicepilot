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
echo "Quick check. It asks the same way the website does, with a short made-up work order:"
cd "$(dirname "$0")/.."
SP_MODEL="$NAME" .venv/bin/python - <<'PY'
from parsers.general import model
text = ("Hilltop Property Group\nWork Order # 5521\nTenant: Jo Park    Phone: 435-555-0101\n"
        "Address: 12 Elm St, Logan, UT 84321\nDescription: Toilet in the main bathroom leaks at the base.\nPriority: Normal")
fields, is_wo, warnings = model.extract(text, "pdf")
for k, v in fields.items():
    print(f"  {k:12} {v}")
print("  looks right" if is_wo and fields["num"] == "5521" and fields["customer"] == "Jo Park"
      else f"  SOMETHING'S OFF (work order: {is_wo}, warnings: {warnings})")
PY
echo
echo "Installed as $NAME. Next, score it against the base model (README.md, step 4)."
