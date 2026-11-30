import sys
from types import SimpleNamespace

from nightcut.transcribe import free_vram, load_asr


def test_load_asr_selects_mps(monkeypatch):
    captured = {}
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
        float16="float16",
        float32="float32",
    )
    fake_transformers = SimpleNamespace(
        pipeline=lambda task, **kwargs: captured.update(task=task, **kwargs) or "pipeline")
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)

    result = load_asr({"model": "whisper-test"})

    assert result == "pipeline"
    assert captured == {"task": "automatic-speech-recognition", "model": "whisper-test",
                        "torch_dtype": "float16", "device": "mps"}


def test_free_vram_releases_mps_cache(monkeypatch):
    calls = []
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: False),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: True)),
        mps=SimpleNamespace(empty_cache=lambda: calls.append("mps")),
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    free_vram()

    assert calls == ["mps"]


def _fake(monkeypatch, *, cuda, hip=None, ones=None):
    captured = {}

    class Tensor:
        def __mul__(self, other):
            return self

        def sum(self):
            return SimpleNamespace(item=lambda: 16.0)

    def make_ones(*args, **kwargs):
        if ones:
            raise ones
        return Tensor()
    fake_torch = SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: cuda),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: False)),
        version=SimpleNamespace(hip=hip),
        ones=make_ones, float16="float16", float32="float32",
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(
        pipeline=lambda task, **kwargs: captured.update(kwargs) or "pipeline"))
    return captured


def test_load_asr_uses_the_radeon_with_rocm(monkeypatch):
    captured = _fake(monkeypatch, cuda=True, hip="7.2.53211")
    load_asr({"model": "whisper-test"})
    assert captured["device"] == 0 and captured["torch_dtype"] == "float16"


def test_load_asr_falls_back_to_cpu_when_the_radeon_has_no_rocm_kernels(monkeypatch):
    captured = _fake(monkeypatch, cuda=True, hip="7.2.53211", ones=RuntimeError("HIP error: invalid device function"))
    load_asr({"model": "whisper-test"})
    assert captured["device"] == -1 and captured["torch_dtype"] == "float32"


def test_load_asr_hints_at_rocm_with_a_radeon_and_cuda_pytorch(monkeypatch, capsys):
    from nightcut import media, transcribe

    _fake(monkeypatch, cuda=False, hip=None)
    monkeypatch.setattr(transcribe.sys, "platform", "win32")
    monkeypatch.setattr(media, "amd_runtime_available", lambda: True)
    load_asr({"model": "whisper-test"})
    assert "update.bat" in capsys.readouterr().out
