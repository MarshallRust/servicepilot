"""Mixing two adapters (training/blend.py) has to come out exactly as the mix of the two."""
import json

import numpy as np

from training import blend
from training.merge_lora import read_safetensors, to_float32, write_safetensors

LAYERS = ("language_model.model.layers.0.self_attn.q_proj", "language_model.model.layers.1.mlp.down_proj")


def fake_adapter(folder, seed):
    rng = np.random.default_rng(seed)
    folder.mkdir(parents=True, exist_ok=True)
    tensors = {}
    for layer in LAYERS:
        a = rng.standard_normal((32, 16)).astype(np.float32)
        b = rng.standard_normal((16, 24)).astype(np.float32)
        tensors[f"{layer}.lora_a"] = ("F32", a.shape, a.tobytes())
        tensors[f"{layer}.lora_b"] = ("F32", b.shape, b.tobytes())
    write_safetensors(folder / "adapters.safetensors", tensors, {"format": "mlx"})
    (folder / "adapter_config.json").write_text(json.dumps(
        {"fine_tune_type": "lora", "num_layers": -1, "resume_adapter_file": "adapters/adapters.safetensors",
         "lora_parameters": {"rank": 16, "scale": 20.0, "dropout": 0.0}}))


def test_a_mix_is_exactly_the_blend_of_the_two(tmp_path):
    fake_adapter(tmp_path / "one", 1)
    fake_adapter(tmp_path / "two", 2)
    out = blend.blend(tmp_path / "one", tmp_path / "two", 0.3, tmp_path / "mix")
    one, _ = read_safetensors(tmp_path / "one" / "adapters.safetensors")
    two, _ = read_safetensors(tmp_path / "two" / "adapters.safetensors")
    mix, _ = read_safetensors(out / "adapters.safetensors")
    x = np.random.default_rng(3).standard_normal((5, 32)).astype(np.float32)
    for layer in LAYERS:
        def ab(t):
            return to_float32(*t[f"{layer}.lora_a"]), to_float32(*t[f"{layer}.lora_b"])
        (a1, b1), (a2, b2), (am, bm) = ab(one), ab(two), ab(mix)
        np.testing.assert_allclose(x @ am @ bm, 0.7 * x @ a1 @ b1 + 0.3 * x @ a2 @ b2, rtol=1e-4, atol=1e-4)
    cfg = json.loads((out / "adapter_config.json").read_text())
    assert cfg["lora_parameters"]["rank"] == 32 and cfg["lora_parameters"]["scale"] == 20.0
    assert "resume_adapter_file" not in cfg


def test_the_weighted_score_counts_real_pdfs_most():
    res = {"real": {"fields": {"num": 1.0, "phone": 0.5}}, "pack": {"right": 30, "total": 60},
           "made_up": {"fields": {"tenant_name": 1.0}}}
    parts, score = blend.overall(res)
    assert parts == {"real": 0.75, "pack": 0.5, "made_up": 1.0}
    assert abs(score - (0.4 * 0.75 + 0.3 * 0.5 + 0.3 * 1.0)) < 1e-9
