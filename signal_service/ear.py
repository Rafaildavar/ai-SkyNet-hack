"""Второй распознаватель для плохого звука: Whisper large-v3-turbo. Устроен иначе, чем GigaAM, и ошибается в других местах.

Работает отдельным процессом: в одном процессе с GigaAM видеоядро Mac падает, а после звонка память сразу свободна для LLM.
На Mac — mlx-whisper, на сервере с Linux — faster-whisper.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from . import config

SR = 16000


def engine() -> str | None:
    return next((m for m in ("mlx_whisper", "faster_whisper") if importlib.util.find_spec(m)), None)


def listen(tracks: list[np.ndarray]) -> list[list[tuple[float, float, str]]]:
    """Дорожки 16 кГц → слова с временем по каждой."""
    with tempfile.TemporaryDirectory() as t:
        src, dst = Path(t) / "in.npz", Path(t) / "out.json"
        np.savez(src, *[np.asarray(x, np.float32) for x in tracks])
        r = subprocess.run([sys.executable, "-m", "signal_service.ear", str(src), str(dst)], cwd=config.REPO, capture_output=True, text=True, timeout=1800)
        if r.returncode or not dst.exists():
            raise RuntimeError("второй распознаватель не сработал")
        return [[tuple(w) for w in ws] for ws in json.loads(dst.read_text("utf-8"))]


def main(src: str, dst: str) -> None:
    sys.path.insert(0, str(config.REPO / "task04"))
    from signal_review.audio import HALLUCINATIONS
    z, out = np.load(src), []
    if engine() == "mlx_whisper":
        import mlx_whisper
        from huggingface_hub import snapshot_download
        name = config.env("SIGNAL_SECOND_ASR", "mlx-community/whisper-large-v3-turbo")
        try:
            path = snapshot_download(name, local_files_only=True)  # веса на месте — в сеть не ходим
        except Exception:
            path = snapshot_download(name)
        run = lambda x: [(s["text"], [(w["start"], w["end"], w["word"]) for w in s.get("words", [])]) for s in mlx_whisper.transcribe(
            x, path_or_hf_repo=path, language="ru", condition_on_previous_text=False, word_timestamps=True)["segments"]]
    else:
        from faster_whisper import WhisperModel
        m = WhisperModel(config.env("SIGNAL_SECOND_ASR", "large-v3-turbo"), compute_type="auto")
        run = lambda x: [(s.text, [(w.start, w.end, w.word) for w in s.words or []]) for s in m.transcribe(
            x, language="ru", condition_on_previous_text=False, word_timestamps=True)[0]]
    for k in z.files:
        out.append([(float(a), float(b), w.strip()) for text, ws in run(z[k]) if not HALLUCINATIONS.search(text) for a, b, w in ws if w.strip()])
    Path(dst).write_text(json.dumps(out, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
