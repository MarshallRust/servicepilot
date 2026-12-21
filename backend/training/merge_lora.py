"""
Bakes a trained adapter (what mlx_lm.lora saves) into the original Hugging Face weights, so
llama.cpp can turn the result into a GGUF file for Ollama.

Why not just use mlx_lm.fuse? When MLX loads Qwen3.5 it changes some weights to suit itself:
it adds 1.0 to every norm weight and reorders the conv weights. mlx_lm.fuse saves them that
way. llama.cpp's converter expects the Hugging Face layout and adds the 1.0 itself, so the norms
end up with 2.0 added and the model writes garbage. Someone who fine-tuned Qwen3.5 with MLX
hit exactly that.

The adapter only changes plain linear layers, and MLX and Hugging Face store those the same way
([out, in]). So this copies the original Hugging Face files and adds the adapter's change to
just those weights. Every other weight stays byte for byte what Qwen shipped.

    python merge_lora.py <original Hugging Face model folder> <adapter folder> <output folder>

Only needs numpy.
"""
import json
import shutil
import struct
import sys
from pathlib import Path

import numpy as np

DTYPES = {"F32": np.float32, "F16": np.float16, "F64": np.float64}


# ---------- safetensors, read and written by hand so this doesn't need torch ----------
# The format: 8 bytes giving the header's length, a JSON header saying where each tensor's
# bytes are, then the raw bytes.

def read_safetensors(path):
    raw = Path(path).read_bytes()
    n = struct.unpack("<Q", raw[:8])[0]
    header = json.loads(raw[8:8 + n])
    meta = header.pop("__metadata__", None)
    body = raw[8 + n:]
    tensors = {name: (info["dtype"], info["shape"], body[info["data_offsets"][0]:info["data_offsets"][1]])
               for name, info in header.items()}
    return tensors, meta


def write_safetensors(path, tensors, meta=None):
    header, chunks, offset = {}, [], 0
    if meta:
        header["__metadata__"] = meta
    for name, (dtype, shape, data) in tensors.items():
        header[name] = {"dtype": dtype, "shape": list(shape), "data_offsets": [offset, offset + len(data)]}
        chunks.append(data)
        offset += len(data)
    head = json.dumps(header, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 8)              # the spec pads the header to 8 bytes
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(head)))
        f.write(head)
        for c in chunks:
            f.write(c)


def to_float32(dtype, shape, data):
    if dtype == "BF16":
        # bfloat16 is the top half of a float32
        return (np.frombuffer(data, np.uint16).astype(np.uint32) << 16).view(np.float32).reshape(shape)
    if dtype not in DTYPES:
        raise SystemExit(f"Don't know how to read {dtype} weights. Is this the original Hugging Face model?")
    return np.frombuffer(data, DTYPES[dtype]).astype(np.float32).reshape(shape)


def from_float32(dtype, arr):
    if dtype == "BF16":
        bits = np.ascontiguousarray(arr, np.float32).view(np.uint32)
        bits = bits + 0x7FFF + ((bits >> 16) & 1)    # round to nearest, ties to even, like torch does
        return (bits >> 16).astype(np.uint16).tobytes()
    return arr.astype(DTYPES[dtype]).tobytes()


# ---------- matching MLX's names to Hugging Face's ----------

def hf_name(mlx_module, hf_names):
    """MLX renames a few top-level prefixes when it loads a model (see sanitize() in
    mlx_lm/models/qwen3_5.py). Undo that, then fall back to matching from "layers." on."""
    guesses = [mlx_module + ".weight"]
    if mlx_module.startswith("language_model.model."):
        guesses.append("model.language_model." + mlx_module[len("language_model.model."):] + ".weight")
    if mlx_module.startswith("language_model.lm_head"):
        guesses.append("lm_head.weight")
    for g in guesses:
        if g in hf_names:
            return g
    if ".layers." in mlx_module:
        tail = "layers." + mlx_module.split(".layers.", 1)[1] + ".weight"
        hits = [n for n in hf_names if n.endswith("." + tail) and "visual" not in n and "vision" not in n]
        if len(hits) == 1:
            return hits[0]
    raise SystemExit(f"Couldn't find the Hugging Face weight for {mlx_module}. Nothing was written")


def merge(hf_dir, adapter_dir, out_dir):
    hf_dir, adapter_dir, out_dir = Path(hf_dir), Path(adapter_dir), Path(out_dir)
    config = json.loads((hf_dir / "config.json").read_text())
    if "quantization" in config or "quantization_config" in config:
        raise SystemExit(f"{hf_dir} is a quantized copy. Point this at the original Hugging Face model folder")
    settings = json.loads((adapter_dir / "adapter_config.json").read_text())
    if settings.get("fine_tune_type", "lora") != "lora":
        raise SystemExit(f"This only merges plain LoRA adapters, not {settings['fine_tune_type']}")
    scale = float(settings["lora_parameters"]["scale"])

    lora, _ = read_safetensors(adapter_dir / "adapters.safetensors")
    pairs = {}
    for name, (dtype, shape, data) in lora.items():
        module, part = name.rsplit(".", 1)
        if part not in ("lora_a", "lora_b"):
            raise SystemExit(f"Unexpected weight in the adapter: {name}. Was it trained with extra layers unfrozen?")
        pairs.setdefault(module, {})[part] = to_float32(dtype, shape, data)

    shards = sorted(hf_dir.glob("*.safetensors"))
    if not shards:
        raise SystemExit(f"No .safetensors files in {hf_dir}")
    where = {}                                   # Hugging Face weight name -> shard file
    for s in shards:
        for n in read_safetensors(s)[0]:
            where[n] = s

    targets = {}                                 # Hugging Face name -> (A, B)
    for module, ab in pairs.items():
        if set(ab) != {"lora_a", "lora_b"}:
            raise SystemExit(f"{module} is missing half its adapter")
        targets[hf_name(module, where)] = (ab["lora_a"], ab["lora_b"])

    out_dir.mkdir(parents=True, exist_ok=True)
    for f in hf_dir.iterdir():                   # config, tokenizer, chat template and so on, unchanged
        if f.is_file() and f.suffix != ".safetensors":
            shutil.copy2(f, out_dir / f.name)

    changed, biggest = 0, 0.0
    for s in shards:
        tensors, meta = read_safetensors(s)
        for name, (dtype, shape, data) in list(tensors.items()):
            if name not in targets:
                continue
            a, b = targets[name]                 # a is [in, rank], b is [rank, out]
            w = to_float32(dtype, shape, data)
            if w.shape != (b.shape[1], a.shape[0]):
                raise SystemExit(f"{name} is {w.shape} but the adapter expects {(b.shape[1], a.shape[0])}")
            delta = scale * (b.T @ a.T)          # the same sum mlx_lm.fuse does (tuner/lora.py)
            biggest = max(biggest, float(np.abs(delta).max() / (np.abs(w).max() + 1e-12)))
            tensors[name] = (dtype, shape, from_float32(dtype, w + delta))
            changed += 1
        write_safetensors(out_dir / s.name, tensors, meta)

    if changed != len(targets):
        raise SystemExit(f"Only found {changed} of the {len(targets)} weights the adapter changes")
    print(f"Merged {len(targets)} adapted weights into {out_dir} (biggest change: {biggest:.1%} of a weight's largest value)")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    merge(*sys.argv[1:])
