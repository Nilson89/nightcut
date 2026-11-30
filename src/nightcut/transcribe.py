"""Whisper transcription of the mic track, restricted to regions with voice."""

from __future__ import annotations

import re
import sys

import numpy as np
from rich.console import Console

console = Console()

# Phrases Whisper tends to invent on noise (mostly from subtitle training data).
HALLUCINATIONS = re.compile(
    r"untertitel|amara\.org|zdf|copyright|www\.|\.de\b|subtitles by|"
    r"vertraue und glaube|göttliche kraft|"
    # alone it is the classic subtitle ending; inside a real goodbye it is kept (episode end!)
    r"^\W*vielen dank fürs zuschauen\W*$",
    re.IGNORECASE,
)
# Whisper's way of "transcribing" music: a lone tag, or one sound repeated over and over.
MUSIC = re.compile(r"^\W*(musik|music|applaus|♪+)\W*$|\b(\w{1,5})\b(?:\W+\2\b){5,}", re.IGNORECASE)


def is_noise(text: str) -> bool:
    return bool(HALLUCINATIONS.search(text) or MUSIC.search(text))


def load_asr(cfg: dict):
    import torch
    from transformers import pipeline

    index = int(cfg.get("device") or 0)  # GPU index (second card in 2-GPU mode)
    if torch.cuda.is_available() and _gpu_usable(torch, index):
        device = index
        dtype = torch.float16
    elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        device = "mps"
        dtype = torch.float16
    else:
        _hint_rocm(torch)
        device = -1
        dtype = torch.float32
    return pipeline("automatic-speech-recognition", model=cfg["model"], torch_dtype=dtype, device=device)


def _is_rocm(torch) -> bool:
    """AMD's PyTorch build: torch.cuda drives the Radeon through HIP."""
    return bool(getattr(getattr(torch, "version", None), "hip", None))


def _gpu_usable(torch, index: int) -> bool:
    """AMD's PyTorch (ROCm) reports a Radeon even when it has no kernels for it (a card older than
    RX 7000): the first real calculation fails. A tiny one up front keeps Whisper on the CPU then."""
    if not _is_rocm(torch):
        return True
    try:
        (torch.ones(8, device=f"cuda:{index}") * 2).sum().item()
        return True
    except Exception as exc:  # noqa: BLE001 - any HIP error means: not this card
        console.print(f"[yellow]Whisper: the Radeon does not work with AMD's PyTorch ({exc}). "
                      "Running on the CPU (slower).[/yellow]")
        return False


def _hint_rocm(torch) -> None:
    """A Radeon in the PC, but the environment has CUDA PyTorch: say how to get Whisper onto it."""
    from .media import amd_runtime_available

    if sys.platform == "win32" and not _is_rocm(torch) and amd_runtime_available():
        console.print("[yellow]Whisper runs on the CPU: this Python environment has no PyTorch for AMD "
                      "Radeon (ROCm). With a Radeon RX 7000/9000 run update.bat once and start nightcut "
                      "with `nightcut ...` instead of `uv run nightcut ...` (see README, AMD Radeon).[/yellow]")


def free_vram() -> None:
    """Call after dropping the last reference to the ASR pipeline."""
    import torch

    if torch.cuda.is_available():
        torch.cuda.empty_cache()  # free VRAM for the next step
    elif hasattr(torch, "mps") and hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        torch.mps.empty_cache()  # release cached unified memory before Ollama/rendering starts


def transcribe_regions(pcm: np.ndarray, sample_rate: int, regions: list[tuple[float, float]], cfg: dict,
                       progress=None) -> list[dict]:
    asr = load_asr(cfg)

    segments: list[dict] = []
    batch = int(cfg["batch_size"])
    for i in range(0, len(regions), batch):
        group = regions[i:i + batch]
        inputs = [
            {"raw": np.asarray(pcm[int(s * sample_rate):int(e * sample_rate)], dtype=np.float32) / 32768.0,
             "sampling_rate": sample_rate}
            for s, e in group
        ]
        results = asr(inputs, batch_size=batch, return_timestamps=True,
                      generate_kwargs={"language": cfg["language"], "task": "transcribe"})
        for (start, end), res in zip(group, results):
            for chunk in res.get("chunks") or [{"timestamp": (0.0, end - start), "text": res["text"]}]:
                text = chunk["text"].strip()
                if not text or is_noise(text):
                    continue
                a, b = chunk["timestamp"]
                a = start + (a or 0.0)
                b = start + (b if b is not None else end - start)
                b = max(min(b, end), a)  # Whisper sometimes returns an end before the start
                segments.append({"start": round(a, 2), "end": round(b, 2), "text": text})
        if progress:
            progress(min(i + batch, len(regions)), len(regions))

    del asr
    free_vram()
    return segments
