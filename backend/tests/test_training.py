"""
Checks for the model training tools in training/. They run with the normal backend setup, no
MLX or Ollama needed:
  - merge_lora.py adds an adapter to the weights with the same math MLX uses, and leaves every
    other weight byte for byte alone (it was also checked against real MLX on a tiny Qwen3.5,
    see the commit that added it)
  - make_data.py's examples are well formed, and every answer can really be found in the text
    the server would see, so the model never learns to make things up
  - score.py grades fairly
"""
import json
import re
import struct
from pathlib import Path

import numpy as np
import pytest

from parsers.general import model
from training import fake, merge_lora, score
from training.make_data import find_span, make_one, phone_span

FIXTURES = Path(__file__).parent / "fixtures"


# ---------- merge_lora ----------

def bf16(a):
    return merge_lora.from_float32("BF16", np.asarray(a, np.float32))


def write_model(folder, tensors, config=None):
    folder.mkdir(parents=True, exist_ok=True)
    merge_lora.write_safetensors(folder / "model.safetensors", tensors, {"format": "pt"})
    (folder / "config.json").write_text(json.dumps(config or {"model_type": "qwen3_5"}))
    (folder / "tokenizer_config.json").write_text('{"chat_template": "x"}')


def test_safetensors_round_trip(tmp_path):
    w = np.arange(12, dtype=np.float32).reshape(3, 4) / 7
    merge_lora.write_safetensors(tmp_path / "a.safetensors", {"w": ("F32", w.shape, w.tobytes()),
                                                              "b": ("BF16", w.shape, bf16(w))}, {"format": "pt"})
    raw = (tmp_path / "a.safetensors").read_bytes()
    assert (8 + struct.unpack("<Q", raw[:8])[0]) % 8 == 0          # header padded like the spec says
    t, meta = merge_lora.read_safetensors(tmp_path / "a.safetensors")
    assert meta == {"format": "pt"}
    assert np.array_equal(merge_lora.to_float32(*t["w"]), w)
    assert np.allclose(merge_lora.to_float32(*t["b"]), w, rtol=1 / 128)


def test_merge_adds_the_adapter_and_nothing_else(tmp_path):
    rng = np.random.default_rng(0)
    q = rng.normal(size=(8, 6)).astype(np.float32)          # [out, in], like torch and MLX both store it
    norm = rng.normal(size=6).astype(np.float32)
    conv = rng.normal(size=(5, 1, 4)).astype(np.float32)
    hf = {
        "model.language_model.layers.0.self_attn.q_proj.weight": ("BF16", q.shape, bf16(q)),
        "model.language_model.layers.0.input_layernorm.weight": ("BF16", norm.shape, bf16(norm)),
        "model.language_model.layers.0.linear_attn.conv1d.weight": ("BF16", conv.shape, bf16(conv)),
        "model.visual.blocks.0.attn.qkv.weight": ("BF16", (2, 2), bf16(np.ones((2, 2)))),
    }
    write_model(tmp_path / "hf", hf)
    a = rng.normal(size=(6, 2)).astype(np.float32)          # lora_a is [in, rank]
    b = rng.normal(size=(2, 8)).astype(np.float32)          # lora_b is [rank, out]
    ad = tmp_path / "adapter"
    ad.mkdir()
    merge_lora.write_safetensors(ad / "adapters.safetensors", {
        "language_model.model.layers.0.self_attn.q_proj.lora_a": ("F32", a.shape, a.tobytes()),
        "language_model.model.layers.0.self_attn.q_proj.lora_b": ("F32", b.shape, b.tobytes())})
    (ad / "adapter_config.json").write_text(json.dumps({"fine_tune_type": "lora", "lora_parameters": {"rank": 2, "scale": 20.0}}))

    merge_lora.merge(tmp_path / "hf", ad, tmp_path / "out")
    out, meta = merge_lora.read_safetensors(tmp_path / "out" / "model.safetensors")
    want = merge_lora.to_float32(*hf["model.language_model.layers.0.self_attn.q_proj.weight"]) + 20.0 * (b.T @ a.T)
    got = merge_lora.to_float32(*out["model.language_model.layers.0.self_attn.q_proj.weight"])
    assert np.allclose(got, want, rtol=1 / 128, atol=1e-6)
    for name in hf:                                         # the rest is exactly what Qwen shipped
        if "q_proj" not in name:
            assert (out[name][0], list(out[name][1]), out[name][2]) == (hf[name][0], list(hf[name][1]), hf[name][2])
    assert meta == {"format": "pt"}
    assert (tmp_path / "out" / "tokenizer_config.json").read_text() == '{"chat_template": "x"}'


def test_merge_refuses_what_it_cant_do_right(tmp_path):
    w = np.ones((4, 3), np.float32)
    write_model(tmp_path / "hf", {"model.layers.0.mlp.up_proj.weight": ("F32", w.shape, w.tobytes())})
    ad = tmp_path / "adapter"
    ad.mkdir()
    a, b = np.ones((5, 2), np.float32), np.ones((2, 4), np.float32)     # built for a 5-wide input, the weight is 3
    merge_lora.write_safetensors(ad / "adapters.safetensors", {
        "model.layers.0.mlp.up_proj.lora_a": ("F32", a.shape, a.tobytes()),
        "model.layers.0.mlp.up_proj.lora_b": ("F32", b.shape, b.tobytes())})
    (ad / "adapter_config.json").write_text(json.dumps({"fine_tune_type": "lora", "lora_parameters": {"scale": 1.0}}))
    with pytest.raises(SystemExit, match="expects"):
        merge_lora.merge(tmp_path / "hf", ad, tmp_path / "out")

    (ad / "adapter_config.json").write_text(json.dumps({"fine_tune_type": "dora", "lora_parameters": {"scale": 1.0}}))
    with pytest.raises(SystemExit, match="dora"):
        merge_lora.merge(tmp_path / "hf", ad, tmp_path / "out")

    write_model(tmp_path / "q", {}, {"model_type": "qwen3_5", "quantization": {"bits": 4}})
    with pytest.raises(SystemExit, match="quantized"):
        merge_lora.merge(tmp_path / "q", ad, tmp_path / "out")


# ---------- make_data ----------

def test_finding_values_in_the_text():
    text = "UNIT:   S\nLOCATION OF WORK:   6880 West Canyon   PO #:   198506\nlronwood Residential  Unit 12B\nCell (435)  555-0101"
    assert find_span("E", text) == ""                       # a lone letter mustn't match some other word
    assert find_span("S", text) == "S"
    assert find_span("6880 West Canyon Ct", text) == "6880 West Canyon"     # OCR lost "Ct"
    assert find_span("Ironwood Residential", text) == "lronwood Residential"  # OCR's spelling, since that's what's there
    assert find_span("2B", text) == ""
    assert find_span("Pinecrest Rentals", text) == ""
    assert phone_span("435-555-0101", text) == "(435) 555-0101"      # as printed, with the extra space taken out
    assert phone_span("435-555-0199", text) == ""


def test_examples_are_well_formed():
    """Text-only examples (no OCR, so this stays quick). Every answer has to be in the text."""
    kinds, layouts = set(), set()
    for seed in range(1, 41):
        ex = make_one((seed, 0.0, False))
        if "dropped" in ex:
            continue
        kinds.add(ex["kind"])
        layouts.add(ex["layout"])
        meta = ex["meta"]
        user, assistant = ex["messages"]
        assert user["role"] == "user" and assistant["role"] == "assistant"
        assert user["content"] == model.prompt_for(meta["text"], meta["source"])   # same wording the server uses
        answer = json.loads(assistant["content"])
        assert list(answer) == model.FIELDS
        assert answer["priority"] in ("low", "normal", "high", "urgent", "not stated")
        plain = model._norm(meta["text"])
        for k in ("work_order_number", "company", "tenant_name", "street_address", "unit", "city_state_zip"):
            assert model._norm(answer[k]) in plain, (seed, k, answer[k])
        if answer["tenant_phone"]:
            assert re.sub(r"\D", "", answer["tenant_phone"])[-10:] in re.sub(r"\D", "", meta["text"])
        if ex["kind"] == "not_work_order":
            assert answer["is_work_order"] is False and not any(answer[k] for k in model.FIELDS[1:-1])
        if ex["kind"] == "work_order":
            assert answer["description"]
    assert kinds >= {"work_order", "not_work_order"} and len(layouts) >= 8


def test_a_scanned_example_goes_through_ocr():
    ex = make_one((3, 1.0, False))
    assert ex["source"] == "ocr" and ex["scanned"]
    assert "(it was a scan" in ex["messages"][0]["content"]


def test_made_up_data_stays_away_from_the_test_pdfs():
    """tests/fixtures is the fair check, so none of its people or companies can show up in training."""
    want = json.loads((FIXTURES / "expected.json").read_text())
    f = fake.Fake(1)
    people = {f.person() for _ in range(3000)}
    companies = {f.company() for _ in range(3000)}
    for w in want.values():
        assert w.get("customer") not in people
        assert w.get("company") not in companies


# ---------- score ----------

def test_scoring_rules():
    assert score.same("tenant_phone", "(435) 555-0101", "435.555.0101")
    assert score.same("street_address", "1550 N 400 E,", "1550 n 400 e")
    assert not score.same("street_address", "220 N Main St", "1550 N 400 E")
    assert not score.same("description", "Garbage disposal jammed", "Toilet is leaking at the base when flushed")
    assert score.same("description", "Toilet leaking at the base when it's flushed", "Toilet is leaking at the base when flushed")
    assert score.same("priority", "not stated", "Not Stated")


def test_scorecard_end_to_end():
    rows = []
    for seed in range(1, 15):
        ex = make_one((seed, 0.0, False))
        if "dropped" not in ex:
            rows.append(ex["meta"])
    perfect = score.score_made_up(lambda text, source: next(r["expected"] for r in rows if r["text"] == text), rows)
    assert all(v == 1.0 for v in perfect["fields"].values()) and perfect["made_up_values"] == 0

    liar = score.score_made_up(lambda text, source: {**next(r["expected"] for r in rows if r["text"] == text),
                                                     "tenant_name": "Zebulon Quackenbush"}, rows)
    assert liar["fields"]["tenant_name"] == 0 and liar["made_up_values"] == len(rows)
