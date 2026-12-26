"""VieNeu TTS in a cancellable subprocess: loads the model once and writes one WAV per sentence.

Request (JSON file): {"voice", "device", "items": [{"id", "text", "path"}]}.
Prints one JSON line per event: {"loading"}, {"backend"}, {"done", "total", "id"}, {"warning"} or {"error", "code"}.
The model comes from the Hugging Face cache set in the environment (HF_HUB_CACHE); the parent sets
HF_HUB_OFFLINE=1 unless the user allowed the download for this run.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from utils.common import StudioError

SAMPLE_RATE = 48000


def emit(**event):
    print(json.dumps(event), flush=True)  # ASCII-escaped: safe on any console code page


def load_engine(device):
    try:
        from vieneu import Vieneu
    except ImportError:
        raise StudioError("missing_vieneu", "Chưa cài thư viện VieNeu TTS (gói vieneu). Cài vào môi trường của ứng dụng rồi thử lại.") from None
    offline = os.environ.get("HF_HUB_OFFLINE") == "1"

    def build(backend, chosen):
        try:
            from utils.dependencies import cpu_threads
            # ONNX on the CPU: on Apple Silicon use the performance cores only (0 = engine default elsewhere).
            extra = {"threads": cpu_threads()} if backend == "onnx" and cpu_threads() else {}
            return Vieneu(backend=backend, device=chosen, **extra)
        except Exception as exc:
            name = type(exc).__name__
            if offline and ("LocalEntryNotFound" in name or "OfflineMode" in name or isinstance(exc, (FileNotFoundError, OSError))):
                raise StudioError("vieneu_model_missing", "Chưa có model VieNeu trên máy. Tích ô cho phép tải model VieNeu trong "
                                  "Cài đặt → Giọng đọc (khoảng 1 GB) rồi bấm Tạo giọng lại.") from None
            raise

    if device in ("cuda", "auto"):
        try:
            import torch
            has_cuda = torch.cuda.is_available()
        except Exception:
            has_cuda = False
        if has_cuda:
            try:
                return build("pytorch", "cuda"), "cuda", []
            except StudioError as exc:
                if exc.code != "vieneu_model_missing":
                    raise
                # The GPU path needs extra model files (PyTorch weights); the CPU/ONNX files may already be here.
                note = "Chưa có file model VieNeu cho GPU; đã tạo giọng bằng CPU. Tích ô cho phép tải model để dùng GPU lần sau."
                return build("onnx", "cpu"), "cpu", [note]
            except Exception as exc:
                note = f"VieNeu trên CUDA không chạy được ({type(exc).__name__}); đã chuyển sang CPU."
                return build("onnx", "cpu"), "cpu", [note]
        if device == "cuda":
            return build("onnx", "cpu"), "cpu", ["Không có CUDA cho VieNeu; tạo giọng bằng CPU."]
    return build("onnx", "cpu"), "cpu", []


def known_voice(engine, voice):
    names = [name for _, name in engine.list_preset_voices()]
    if voice in names:
        return voice
    resolve = getattr(engine, "resolve_voice_name", None)
    resolved = resolve(voice) if resolve else None
    if resolved in names:
        return resolved
    shown = ", ".join(names[:10])
    raise StudioError("tts_voice", f"Model VieNeu không có giọng \"{voice}\". Giọng có sẵn: {shown}…")


def write_wav(audio, path):
    import wave
    import numpy as np
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not samples.size or not np.all(np.isfinite(samples)):
        raise StudioError("vieneu_audio", "VieNeu trả audio trống hoặc lỗi cho một câu.")
    pcm = np.round(np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    path = Path(path)
    temporary = path.with_name(path.name + ".part")
    try:
        with wave.open(str(temporary), "wb") as output:
            output.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            output.writeframes(pcm.tobytes())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def run(request):
    items = request["items"]
    emit(loading=True, total=len(items))
    engine, backend, notes = load_engine(request.get("device", "cpu"))
    if int(getattr(engine, "sample_rate", SAMPLE_RATE)) != SAMPLE_RATE:
        raise StudioError("vieneu_audio", "Model VieNeu không trả audio 48 kHz như mong đợi.")
    for note in notes:
        emit(warning=note)
    emit(backend=backend)
    voice = known_voice(engine, request["voice"])
    for index, item in enumerate(items, 1):
        audio = engine.infer(item["text"], voice=voice)
        write_wav(audio, item["path"])
        emit(done=index, total=len(items), id=item["id"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    try:
        run(json.loads(args.request.read_text(encoding="utf-8")))
        return 0
    except StudioError as exc:
        emit(error=str(exc), code=exc.code)
    except Exception as exc:
        emit(error="VieNeu TTS gặp lỗi khi tạo giọng. Thử lại hoặc chọn thiết bị CPU.", code="vieneu_failed", kind=type(exc).__name__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
