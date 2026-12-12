"""Train a LoRA adapter on page and figure examples (build_training.py), the base model held in 4 bit across the GPUs.

    python train_lora.py --model <dir> --data <dir> --out <adapter dir> [--max-steps 30] [--max-len 16384]

Loss is taken on the answer only. Every step logs its time, sequence length and the peak memory of each GPU to
<out>/train_log.jsonl, so a short run sizes a long one.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import random
import re
import time
from pathlib import Path

import torch
import torch.nn.functional as F
from PIL import Image
from torch.utils.checkpoint import checkpoint
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig

FIGURE_SYSTEM = ("You read figures of scientific papers for a thermodynamic database. You give axis calibrations and "
                 "the positions of data markers as JSON, nothing else.")
# Projections of the language model only; the vision tower and the output head stay as trained.
TARGET = r".*language_model.*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj|in_proj_qkvz|in_proj_ba|out_proj)$"


def examples(data: Path, split: str) -> list[dict]:
    return [json.loads(x) for x in (data / f"{split}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]


def encode(proc, ex: dict, data: Path, system_page: str, max_len: int):
    system = system_page if ex["system"] == "page" else FIGURE_SYSTEM
    image = Image.open(data / ex["images"][0]).convert("RGB")
    prompt = [{"role": "system", "content": [{"type": "text", "text": system}]},
              {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": ex["user"]}]}]
    full = prompt + [{"role": "assistant", "content": [{"type": "text", "text": ex["assistant"]}]}]
    # Thinking off, as the reader serves the model. Passed directly: a chat_template_kwargs dict is ignored here.
    kw = {"enable_thinking": False} if "qwen" in proc.__class__.__name__.lower() else {}
    text_p = proc.apply_chat_template(prompt, add_generation_prompt=True, tokenize=False, **kw)
    text_f = proc.apply_chat_template(full, tokenize=False, **kw)
    if kw and not text_p.endswith("<think>\n\n</think>\n\n"):
        raise ValueError("the prompt does not close the thinking block; thinking is not off")
    # The answer follows the prompt exactly as the server builds it. Gemma's template opens an empty thinking block in
    # the generation prompt but leaves it out of a finished turn, so the full chat is the prompt, the answer and the
    # template's own end of turn, taken from the finished rendering.
    answer = ex["assistant"]
    at = text_f.rfind(answer)
    if at < 0:
        raise ValueError(f"{ex['id']}: the answer is not in the rendered chat")
    text_f = text_p + answer + text_f[at + len(answer):]
    enc_p = proc(text=[text_p], images=[image], return_tensors="pt")
    enc = proc(text=[text_f], images=[image], return_tensors="pt")
    n = enc["input_ids"].shape[1]
    if n > max_len:
        return None, n
    enc["answer_from"] = enc_p["input_ids"].shape[1]
    return enc, n


def answer_loss(model, enc: dict, device, chunk: int = 1024):
    """Mean cross entropy over the answer tokens, the output head applied a chunk at a time and recomputed in the
    backward pass: a page answer of several thousand tokens times a 248k vocabulary does not fit as one tensor."""
    start = enc.pop("answer_from")
    base = model.get_base_model()
    hidden = base.model(**{k: v.to(device) for k, v in enc.items()}).last_hidden_state[0]
    ids = enc["input_ids"][0].to(hidden.device)
    h, target = hidden[start - 1:-1], ids[start:]

    # Gemma caps its output scores (cap * tanh(logit / cap)); the loss has to see what the model computes.
    cfg = base.config
    cap = getattr(getattr(cfg, "text_config", cfg), "final_logit_softcapping", None)

    def part(x, t):
        logits = base.lm_head(x).float()
        if cap:
            logits = cap * torch.tanh(logits / cap)
        return F.cross_entropy(logits, t.to(base.lm_head.weight.device), reduction="sum")

    total = sum(checkpoint(part, h[i:i + chunk], target[i:i + chunk], use_reentrant=False)
                for i in range(0, len(target), chunk))
    return total / len(target)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, type=Path)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--max-steps", type=int, default=30)
    ap.add_argument("--max-len", type=int, default=16384)
    ap.add_argument("--rank", type=int, default=32)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--accum", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-memory", default="",
                    help="weights per GPU, e.g. 0:12GiB,1:20GiB; the first GPU also holds the embeddings and the "
                         "vision tower, so a smaller share there leaves room for activations")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    log = (a.out / "train_log.jsonl").open("a", encoding="utf-8")

    def note(**kw):
        log.write(json.dumps({"time": time.strftime("%H:%M:%S"), **kw}) + "\n")
        log.flush()
        print(json.dumps(kw), flush=True)

    note(event="kernels", **{m: importlib.util.find_spec(m) is not None
                             for m in ("fla", "causal_conv1d", "flash_attn", "bitsandbytes")})
    proc = AutoProcessor.from_pretrained(a.model)
    t0 = time.time()
    model = AutoModelForImageTextToText.from_pretrained(
        a.model, device_map="auto", dtype=torch.bfloat16,
        max_memory={int(k): v for k, v in (x.split(":") for x in a.max_memory.split(","))} if a.max_memory else None,
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True,
                                               llm_int8_skip_modules=["lm_head", "visual", "vision_tower",
                                                                      "multi_modal_projector", "embed_vision"]))
    note(event="loaded", seconds=round(time.time() - t0), memory_gib=[round(torch.cuda.memory_allocated(d) / 2**30, 1)
                                                                       for d in range(torch.cuda.device_count())])
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True,
                                            gradient_checkpointing_kwargs={"use_reentrant": False})
    names = [n for n, _ in model.named_modules() if re.match(TARGET, n)]
    note(event="targets", count=len(names), sample=names[:4] + names[-2:])
    if not names:
        raise SystemExit("no LoRA target matched; module names: " + ", ".join(n for n, _ in list(model.named_modules())[:60]))
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=2 * a.rank, lora_dropout=0.05,
                                             target_modules=TARGET, task_type="CAUSAL_LM"))
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    note(event="lora", trainable_millions=round(trainable / 1e6, 1))
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=a.lr, weight_decay=0.0)

    system_page = (a.data / "system_page.txt").read_text(encoding="utf-8")
    train = examples(a.data, "train")
    random.Random(a.seed).shuffle(train)
    first = next(p for p in model.parameters()).device
    model.train()
    step, done, skipped = 0, 0, 0
    for ex in train:
        if step >= a.max_steps:
            break
        enc, n = encode(proc, ex, a.data, system_page, a.max_len)
        if enc is None:
            skipped += 1
            note(event="skip", id=ex["id"], tokens=n)
            continue
        for d in range(torch.cuda.device_count()):
            torch.cuda.reset_peak_memory_stats(d)
        t = time.time()
        loss = answer_loss(model, enc, first) / a.accum
        loss.backward()
        done += 1
        if done % a.accum == 0:
            torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
            opt.step()
            opt.zero_grad(set_to_none=True)
            step += 1
        torch.cuda.synchronize()
        note(event="example", id=ex["id"], kind=ex["kind"], tokens=n, loss=round(loss.item() * a.accum, 4),
             seconds=round(time.time() - t, 1), step=step,
             peak_gib=[round(torch.cuda.max_memory_allocated(d) / 2**30, 1) for d in range(torch.cuda.device_count())])
    model.save_pretrained(a.out)
    note(event="saved", examples=done, steps=step, skipped=skipped)


if __name__ == "__main__":
    main()
