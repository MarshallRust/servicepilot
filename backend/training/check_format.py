"""
Shows exactly what a training example looks like to the model, and makes sure it lines up with
how Ollama asks the model with thinking turned off (model.py sends "think": false).

Qwen3.5 can "think" before it answers. With thinking off, the answer starts right after an
empty <think></think> block. Training has to put the answer in that same spot, or the trained
model learns a slightly different format than the one it gets asked in. If Qwen's chat template
doesn't put that block in on its own, this adds it to every example (train, valid and test) so
they line up.
"""
import json
import sys
from pathlib import Path

import yaml
from transformers import AutoTokenizer

HERE = Path(__file__).resolve().parent
EMPTY_THINK = "<think>\n\n</think>\n\n"


def lines_up(tok, msgs):
    trained = tok.apply_chat_template(msgs, tokenize=False)
    asked = tok.apply_chat_template(msgs[:-1], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    answer = msgs[-1]["content"].removeprefix(EMPTY_THINK)
    return trained.startswith(asked) and trained[len(asked):].startswith(answer), trained, asked


def main():
    # python check_format.py [config]. Reads the model and the data folder from the config
    config = yaml.safe_load(open(HERE / (sys.argv[1] if len(sys.argv) > 1 else "lora_config.yaml")))
    data = HERE / config["data"]
    tok = AutoTokenizer.from_pretrained(config["model"])
    msgs = json.loads(open(data / "train.jsonl").readline())["messages"]
    ok, trained, asked = lines_up(tok, msgs)
    if not ok:
        fixed = msgs[:-1] + [{"role": "assistant", "content": EMPTY_THINK + msgs[-1]["content"].removeprefix(EMPTY_THINK)}]
        ok, trained, _ = lines_up(tok, fixed)
        if not ok:
            print("The training format doesn't line up with how the model gets asked with thinking off.")
            print("Training example ends with:\n..." + trained[-300:])
            print("\nHow it gets asked ends with:\n..." + asked[-200:])
            sys.exit(1)
        for split in ("train", "valid", "test"):
            path = data / f"{split}.jsonl"
            rows = [json.loads(line) for line in open(path)]
            for r in rows:
                r["messages"][-1]["content"] = EMPTY_THINK + r["messages"][-1]["content"].removeprefix(EMPTY_THINK)
            path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        print("Added the empty <think></think> block to every answer so it matches how Ollama asks.")
    answer_len = len(msgs[-1]["content"])
    print("How the end of a training example looks:\n")
    print("..." + trained[-(answer_len + 200):])
    print("\nOK: the answer starts right where the model starts writing with thinking off, same as Ollama.")


if __name__ == "__main__":
    main()
