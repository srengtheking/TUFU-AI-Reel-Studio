"""Low-memory loaders for VoxCPM2: ``load_model`` (CPU) and ``load_model_cuda`` (4 GB NVIDIA cards). Experimental, not
part of the official package.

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


SHORT_LETTERS = 140  # 420 tokens; the reference voice takes up to 190, and the speech 6 a second


class Int8Linear(nn.Module):
    """GPU: weights stored in int8 (one scale per output channel), turned back into bf16 for each calculation."""

    def __init__(self, weight: torch.Tensor, bias: torch.Tensor | None):
        super().__init__()
        scale = (weight.abs().amax(dim=1, keepdim=True) / 127).clamp(min=1e-12)
        self.register_buffer("weight_int8", torch.round(weight / scale).clamp(-127, 127).to(torch.int8))
        self.register_buffer("scale", scale.to(torch.bfloat16))
        self.register_buffer("bias", None if bias is None else bias.to(torch.bfloat16))
        self.in_features, self.out_features = weight.shape[1], weight.shape[0]

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return F.linear(x, self.weight_int8.to(x.dtype) * self.scale, self.bias)


class HostEmbedding(nn.Module):
    """GPU: the token table (300 MB) stays in RAM; only the few looked-up rows go to the card."""

    def __init__(self, weight: torch.Tensor, padding_idx: int | None):
        super().__init__()
        self._table = weight.to(torch.bfloat16)  # not a buffer: .to("cuda") must not move it
        self.padding_idx = padding_idx

    def forward(self, ids: torch.Tensor) -> torch.Tensor:
        return F.embedding(ids.cpu(), self._table, self.padding_idx).to(ids.device)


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


def return_file_pages() -> None:
    """Windows counts every page of the memory-mapped 4.6 GB checkpoint that was read as used memory until the file is closed, and the PC had
    under 100 MB free for a moment. Give them back: they stay in the file cache and cost nothing to forget. Other systems do this themselves."""
    if sys.platform != "win32":
        return
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetProcessWorkingSetSize.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t]
    everything = ctypes.c_size_t(-1).value
    kernel.SetProcessWorkingSetSize(kernel.GetCurrentProcess(), everything, everything)


def fit_buffer(model, letters: int, longest: int) -> int:  # type: ignore[no-untyped-def]
    """The buffer of the language models for this text. Khmer takes 3 tokens a letter. With 2048 for every line the model needed 4157 MB of a 4 GB
    card and a line took 15 to 75 s; with 1024 it is 3600 MB and 5 to 14 s, and the sound is the same."""
    from voxcpm.model.utils import get_dtype

    tts = model.tts_model
    size = min(longest, 1024 if letters <= SHORT_LETTERS else longest)
    if getattr(tts, "tufu_buffer", None) != size:
        for lm in (tts.base_lm, tts.residual_lm):
            lm.kv_cache = None
        torch.cuda.empty_cache()
        for lm in (tts.base_lm, tts.residual_lm):
            lm.setup_cache(1, size, tts.device, get_dtype(tts.config.dtype))
        tts.tufu_buffer = size
    return size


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


def _parts(path: str, max_length: int):  # type: ignore[no-untyped-def]
    """Config, tokenizer and the audio decoder (float32) of a VoxCPM2 folder."""
    from transformers import LlamaTokenizerFast
    from voxcpm.model.voxcpm2 import AudioVAEV2, VoxCPMConfig

    p = Path(path)
    text = (p / "config.json").read_text(encoding="utf-8")
    if json.loads(text).get("architecture", "").lower() != "voxcpm2":
        raise ValueError("low-memory mode supports VoxCPM2 checkpoints only")
    cfg = VoxCPMConfig.model_validate_json(text)
    cfg.max_length = min(cfg.max_length, max_length)
    vcfg = getattr(cfg, "audio_vae_config", None)
    vae = AudioVAEV2(config=vcfg) if vcfg else AudioVAEV2()
    sd = torch.load(p / "audiovae.pth", map_location="cpu", weights_only=True)
    missing, _ = vae.load_state_dict(sd.get("state_dict", sd), strict=False)
    if missing:
        raise RuntimeError(f"AudioVAE weights missing: {missing[:5]}")
    return cfg, LlamaTokenizerFast.from_pretrained(str(p)), vae.float()


def _wrap(model):  # type: ignore[no-untyped-def]
    from voxcpm import VoxCPM

    model = model.eval()
    for prm in model.parameters():
        prm.requires_grad_(False)
    obj = VoxCPM.__new__(VoxCPM)
    obj.tts_model = model
    obj.text_normalizer = None
    obj.denoiser = None
    return obj


class Tensors:
    """A safetensors file, one tensor at a time. The library maps the whole file, and Windows counts all 4.6 GB of it as memory in use."""

    TYPES = {"BF16": torch.bfloat16, "F16": torch.float16, "F32": torch.float32, "I64": torch.int64, "I32": torch.int32, "BOOL": torch.bool}

    def __init__(self, path: Path):
        self.file = open(path, "rb")  # noqa: SIM115 - closed by __exit__
        size = int.from_bytes(self.file.read(8), "little")
        self.table = {k: v for k, v in json.loads(self.file.read(size)).items() if k != "__metadata__"}
        self.begin = 8 + size

    def __enter__(self) -> Tensors:
        return self

    def __exit__(self, *_: object) -> None:
        self.file.close()

    def keys(self) -> list[str]:
        return list(self.table)

    def get_tensor(self, name: str) -> torch.Tensor:
        x = self.table[name]
        a, b = x["data_offsets"]
        self.file.seek(self.begin + a)
        data = bytearray(b - a)
        if self.file.readinto(data) != b - a:
            raise OSError(f"The model file ends inside {name}")
        return torch.frombuffer(data, dtype=self.TYPES[x["dtype"]]).reshape(x["shape"])


def load_model_cuda(path: str, mode: str = "int8-lm", max_length: int = 2048, log=print):  # type: ignore[no-untyped-def]
    """VoxCPM2 on a 4 GB NVIDIA card: the two language models in int8, everything else in the checkpoint's own bf16, the
    audio decoder in float32. Tensors go to the card one at a time, so neither RAM nor VRAM ever holds a second copy."""
    from voxcpm.model.voxcpm2 import VoxCPM2Model

    if mode not in ("int8-lm", "bf16"):
        raise ValueError("on the GPU VOXCPM_LOWMEM must be int8-lm or bf16")
    cfg, tok, vae = _parts(path, max_length)
    with _weights_on_meta():
        model = VoxCPM2Model(cfg, tok, vae, None, device="cuda")
    n_q = n_b = 0
    read = 0
    with Tensors(Path(path) / "model.safetensors") as f:
        keys = set(f.keys())
        for name, mod in list(model.named_modules()):
            if name.startswith("audio_vae") or not isinstance(mod, (nn.Embedding, nn.Linear)) or not mod.weight.is_meta:
                continue
            if read > 400e6:
                return_file_pages()
                read = 0
            w = f.get_tensor(name + ".weight")
            read += w.nbytes
            keys.discard(name + ".weight")
            if isinstance(mod, nn.Embedding):
                _set(model, name, HostEmbedding(w.clone(), mod.padding_idx))
                continue
            bias = None
            if mod.bias is not None:
                bias = f.get_tensor(name + ".bias").cuda()
                keys.discard(name + ".bias")
            if mode == "int8-lm" and w.numel() >= QUANT_MIN and name.startswith(QUANT_SCOPES["int8-lm"]):
                _set(model, name, Int8Linear(w.cuda().float(), bias))
                n_q += 1
            else:
                lin = nn.Linear(mod.in_features, mod.out_features, bias=bias is not None, device="meta")
                lin.weight = nn.Parameter(w.cuda().to(torch.bfloat16), requires_grad=False)
                if bias is not None:
                    lin.bias = nn.Parameter(bias.to(torch.bfloat16), requires_grad=False)
                _set(model, name, lin)
                n_b += 1
        for key in sorted(keys):  # norms and other small tensors
            mod_name, _, attr = key.rpartition(".")
            mod = model.get_submodule(mod_name)
            cur = getattr(mod, attr)
            t = f.get_tensor(key).to("cuda", torch.bfloat16 if cur.is_floating_point() else cur.dtype)
            if isinstance(cur, nn.Parameter):
                setattr(mod, attr, nn.Parameter(t, requires_grad=False))
            else:
                mod.register_buffer(attr, t)
    left = [n for n, t in [*model.named_parameters(), *model.named_buffers()] if t.is_meta]
    if left:
        raise RuntimeError(f"low-memory load left tensors unset: {left[:5]}")
    model.audio_vae = None  # .to(bf16) below is for the rest of the model only
    model = model.to("cuda", torch.bfloat16)
    model.audio_vae = vae.to("cuda")
    torch.cuda.empty_cache()
    trim_memory()
    log(f"[lowmem] cuda {mode}: {n_q} int8, {n_b} bf16 linear layers, max_length {cfg.max_length}, "
        f"{torch.cuda.memory_allocated() / 1e6:.0f} MB on the card")
    return _wrap(model)


def load_model(path: str, mode: str = "int8", max_length: int = 4096, log=print):  # type: ignore[no-untyped-def]
    """Return an official ``voxcpm.VoxCPM`` object whose ``tts_model`` was loaded with low memory."""
    from safetensors import safe_open
    from voxcpm.model.voxcpm2 import VoxCPM2Model

    if mode not in QUANT_SCOPES:
        raise ValueError(f"VOXCPM_LOWMEM must be one of {sorted(QUANT_SCOPES)} (got {mode!r})")
    scopes = QUANT_SCOPES[mode]
    torch.backends.quantized.engine = "x86" if "x86" in torch.backends.quantized.supported_engines else "fbgemm"
    p = Path(path)
    cfg, tok, vae = _parts(path, max_length)
    cfg.dtype = "float32"  # activations + KV cache; weights are int8 / bf16 below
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
    trim_memory()
    log(f"[lowmem] {mode}: {n_q} int8, {n_b} bf16, {n_f} float32 linear layers, max_length {cfg.max_length}")
    return _wrap(model)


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
