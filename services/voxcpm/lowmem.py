"""Low-memory loader for VoxCPM2 on CPU (experimental, not part of the official package).

Why: the official ``VoxCPM2Model.from_local`` builds the whole 2.3B-parameter model in float32 (~9 GB),
converts it to bf16 and then reads the full 4.6 GB checkpoint, so it needs ~10+ GB at peak.

How: the model is built from the official classes with every ``nn.Linear``/``nn.Embedding`` weight on the
``meta`` device (no memory), then filled one tensor at a time from the memory-mapped safetensors file.
Large linear layers become dynamic int8 (per-channel weights, PyTorch ``quantize_dynamic`` kernels);
small ones stay float32; the token embedding stays bf16 (cast to float32 on lookup).
Activations and KV caches run in float32. Peak RAM ≈ the int8 model (~2.5 GB) + one layer + caches.

Quality may differ from the official bf16 model: measure before relying on it.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path

import torch
import torch.nn.functional as F
from torch import nn

QUANT_MIN = int(os.getenv("VOXCPM_QUANT_MIN", "1000000"))  # linear layers with >= this many weights -> int8
# Which large linear layers become int8; the other large ones stay bf16 (computed in float32).
# int8-lm: only the two language models (diffusion decoder + local encoder in bf16)   <- default
# int8:    also the local encoder and the diffusion decoder (smallest, but see PROGRESS: output was noise)
# Large layers to keep in float32 instead of bf16. Measured on i5-13500H (4 vCPU): diffusion decoder in
# float32 = RTF ~7-9.5 at ~5.05 GB RSS; in bf16 (default) = RTF ~10 at ~4.3 GB. Its int8 version produced noise.
# Faster but more RAM: VOXCPM_FP32_SCOPES=feat_decoder.
FP32_SCOPES = tuple(x for x in os.getenv("VOXCPM_FP32_SCOPES", "").split(",") if x)
QUANT_SCOPES = {
    "int8": ("base_lm.", "residual_lm.", "feat_encoder.", "feat_decoder."),
    "int8-lm": ("base_lm.", "residual_lm."),
}


class BF16Linear(nn.Module):
    """Linear layer stored and computed in bf16 (half of float32); float32 in/out."""

    def __init__(self, weight: torch.Tensor, bias: torch.Tensor | None):
        super().__init__()
        self.weight = nn.Parameter(weight.to(torch.bfloat16), requires_grad=False)
        self.bias = None if bias is None else nn.Parameter(bias.float(), requires_grad=False)
        self.in_features, self.out_features = weight.shape[1], weight.shape[0]

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = F.linear(x.to(torch.bfloat16), self.weight).float()
        return y if self.bias is None else y + self.bias


class BF16Embedding(nn.Module):
    """Token embedding kept in bf16 (half the RAM of float32); returns float32 vectors."""

    def __init__(self, weight: torch.Tensor, padding_idx: int | None):
        super().__init__()
        self.weight = nn.Parameter(weight.to(torch.bfloat16), requires_grad=False)
        self.padding_idx = padding_idx

    def forward(self, ids: torch.Tensor) -> torch.Tensor:
        return F.embedding(ids, self.weight, self.padding_idx).float()


@contextlib.contextmanager
def _weights_on_meta():
    lin_init, emb_init = nn.Linear.__init__, nn.Embedding.__init__

    def linear(self, *a, **kw):  # type: ignore[no-untyped-def]
        kw["device"] = "meta"
        lin_init(self, *a, **kw)

    def embedding(self, *a, **kw):  # type: ignore[no-untyped-def]
        kw["device"] = "meta"
        emb_init(self, *a, **kw)

    nn.Linear.__init__, nn.Embedding.__init__ = linear, embedding  # type: ignore[method-assign]
    try:
        yield
    finally:
        nn.Linear.__init__, nn.Embedding.__init__ = lin_init, emb_init  # type: ignore[method-assign]


def trim_memory() -> None:
    """Return freed heap pages to the OS (glibc keeps them after the per-layer conversions)."""
    import ctypes
    import gc

    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        pass


def generate_lowmem(model, **kwargs):  # type: ignore[no-untyped-def]
    """Like ``VoxCPM.generate`` but decodes audio in streaming chunks (official generate_streaming),
    which avoids the large float32 AudioVAE decode of the whole sentence at once."""
    import numpy as np

    chunks = [c for c in model.generate_streaming(**kwargs)]
    trim_memory()
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def _set(root: nn.Module, name: str, module: nn.Module) -> None:
    parent, _, child = name.rpartition(".")
    setattr(root.get_submodule(parent) if parent else root, child, module)


def load_model(path: str, mode: str = "int8", max_length: int = 4096, log=print):  # type: ignore[no-untyped-def]
    """Return an official ``voxcpm.VoxCPM`` object whose ``tts_model`` was loaded with low memory."""
    from safetensors import safe_open
    from transformers import LlamaTokenizerFast
    from voxcpm import VoxCPM
    from voxcpm.model.voxcpm2 import AudioVAEV2, VoxCPM2Model, VoxCPMConfig

    if mode not in QUANT_SCOPES:
        raise ValueError(f"VOXCPM_LOWMEM must be one of {sorted(QUANT_SCOPES)} (got {mode!r})")
    scopes = QUANT_SCOPES[mode]
    torch.backends.quantized.engine = "x86" if "x86" in torch.backends.quantized.supported_engines else "fbgemm"
    p = Path(path)
    cfg = VoxCPMConfig.model_validate_json((p / "config.json").read_text(encoding="utf-8"))
    if json.loads((p / "config.json").read_text(encoding="utf-8")).get("architecture", "").lower() != "voxcpm2":
        raise ValueError("low-memory mode supports VoxCPM2 checkpoints only")
    cfg.dtype = "float32"  # activations + KV cache; weights are int8 / bf16 below
    cfg.max_length = min(cfg.max_length, max_length)
    tok = LlamaTokenizerFast.from_pretrained(str(p))
    vcfg = getattr(cfg, "audio_vae_config", None)
    vae = AudioVAEV2(config=vcfg) if vcfg else AudioVAEV2()
    sd = torch.load(p / "audiovae.pth", map_location="cpu", weights_only=True)
    missing, unexpected = vae.load_state_dict(sd.get("state_dict", sd), strict=False)
    if missing:
        raise RuntimeError(f"AudioVAE weights missing: {missing[:5]}")
    vae = vae.float()
    del sd
    with _weights_on_meta():
        model = VoxCPM2Model(cfg, tok, vae, None, device="cpu")
    model.audio_vae = vae
    n_q = n_f = n_b = 0
    with safe_open(str(p / "model.safetensors"), "pt", device="cpu") as f:
        keys = set(f.keys())
        for name, mod in list(model.named_modules()):
            if name.startswith("audio_vae"):
                continue
            if isinstance(mod, nn.Embedding) and mod.weight.is_meta:
                _set(model, name, BF16Embedding(f.get_tensor(name + ".weight"), mod.padding_idx))
                keys.discard(name + ".weight")
            elif isinstance(mod, nn.Linear) and mod.weight.is_meta:
                w = f.get_tensor(name + ".weight").float()
                keys.discard(name + ".weight")
                lin = nn.Linear(mod.in_features, mod.out_features, bias=mod.bias is not None, device="meta")
                lin.weight = nn.Parameter(w, requires_grad=False)
                if mod.bias is not None:
                    lin.bias = nn.Parameter(f.get_tensor(name + ".bias").float(), requires_grad=False)
                    keys.discard(name + ".bias")
                if w.numel() >= QUANT_MIN and name.startswith(scopes):
                    lin.qconfig = torch.ao.quantization.per_channel_dynamic_qconfig
                    _set(model, name, torch.ao.nn.quantized.dynamic.Linear.from_float(lin))
                    n_q += 1
                elif w.numel() >= QUANT_MIN and not name.startswith(FP32_SCOPES):
                    _set(model, name, BF16Linear(w, lin.bias))
                    n_b += 1
                else:
                    _set(model, name, lin)
                    n_f += 1
                del w, lin
        for key in sorted(keys):  # norms and other small tensors
            mod_name, _, attr = key.rpartition(".")
            mod = model.get_submodule(mod_name)
            cur = getattr(mod, attr)
            t = f.get_tensor(key).to(torch.float32 if cur.is_floating_point() else cur.dtype)
            if isinstance(cur, nn.Parameter):
                setattr(mod, attr, nn.Parameter(t, requires_grad=False))
            else:
                mod.register_buffer(attr, t)
    left = [n for n, t in [*model.named_parameters(), *model.named_buffers()] if t.is_meta]
    if left:
        raise RuntimeError(f"low-memory load left tensors unset: {left[:5]}")
    model = model.eval()
    for prm in model.parameters():
        prm.requires_grad_(False)
    trim_memory()
    log(f"[lowmem] {mode}: {n_q} int8, {n_b} bf16, {n_f} float32 linear layers, max_length {cfg.max_length}")
    obj = VoxCPM.__new__(VoxCPM)
    obj.tts_model = model
    obj.text_normalizer = None
    obj.denoiser = None
    return obj


if __name__ == "__main__":  # python lowmem.py /data/models/VoxCPM2 [int8|int8-lm]
    import time

    import psutil

    t = time.time()
    m = load_model(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "int8-lm")
    print(f"loaded in {time.time() - t:.1f} s, RSS {psutil.Process().memory_info().rss / 1e6:.0f} MB", flush=True)
    t = time.time()
    wav = generate_lowmem(m, text="Hello, this is a low memory test.", inference_timesteps=10)
    sr = m.tts_model.sample_rate
    print(f"generated {len(wav) / sr:.2f} s audio in {time.time() - t:.1f} s, RSS {psutil.Process().memory_info().rss / 1e6:.0f} MB")
