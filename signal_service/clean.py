"""Очистка телефонной записи перед распознаванием. Всё локально, на CPU.

Шаги по каждому каналу: срез постоянной составляющей и гула ниже 80 Гц → нейросетевое шумоподавление →
подмешивание части исходного сигнала (полностью «вычищенный» звук теряет тихие согласные и портит распознавание).
Сколько подмешивать и какую модель брать, выбрано замером WER: signal_service/tools/bench_denoise.py.

Детектор речи, наоборот, получает полностью очищенный звук. Громкость и тон для интонации считаются по исходному за вычетом
шума в паузах: фильтр меняет уровень, и отклонения в децибелах стали бы отклонениями фильтра, а не голоса.
"""
import os
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

SR = 16000
MODELS = Path(os.environ.get("SIGNAL_MODELS", Path(__file__).resolve().parent.parent / ".models"))
KINDS = {"gtcrn": "gtcrn_simple.onnx", "dpdfnet": "dpdfnet_baseline.onnx", "dpdfnet2": "dpdfnet2.onnx"}
_lock = threading.Lock()


@lru_cache(maxsize=4)
def _denoiser(kind: str):
    import sherpa_onnx as so
    path = MODELS / KINDS[kind]
    if not path.exists():
        raise FileNotFoundError(f"нет модели очистки {path}: запустите python -m signal_service.tools.fetch_models")
    mc = so.OfflineSpeechDenoiserModelConfig(num_threads=4)
    if kind == "gtcrn":
        mc.gtcrn = so.OfflineSpeechDenoiserGtcrnModelConfig(model=str(path))
    else:
        mc.dpdfnet = so.OfflineSpeechDenoiserDpdfNetModelConfig(model=str(path))
    return so.OfflineSpeechDenoiser(so.OfflineSpeechDenoiserConfig(model=mc))


def available(kind: str) -> bool:
    return kind in KINDS and (MODELS / KINDS[kind]).exists()


def highpass(x: np.ndarray) -> np.ndarray:
    from scipy.signal import butter, sosfiltfilt
    return sosfiltfilt(butter(4, 80, "highpass", fs=SR, output="sos"), x - x.mean()).astype(np.float32)


def neural(x: np.ndarray, kind: str) -> np.ndarray:
    with _lock:
        r = _denoiser(kind).run(np.ascontiguousarray(x, np.float32), SR)
    y = np.asarray(r.samples, np.float32)
    if r.sample_rate != SR:
        from scipy.signal import resample_poly
        y = resample_poly(y, SR, r.sample_rate).astype(np.float32)
    return np.pad(y, (0, max(0, len(x) - len(y))))[:len(x)]


def snr_db(x: np.ndarray) -> float:
    """Оценка отношения речь/шум: громкие кадры 20 мс против тихих. Нужна для отчёта о качестве записи."""
    n = SR // 50
    k = len(x) // n
    if k < 10:
        return 0.0
    db = 10 * np.log10((x[:k * n].reshape(k, n) ** 2).mean(1) + 1e-10)
    db = db[db > -85]  # цифровая тишина между репликами — не шум
    return float(np.percentile(db, 95) - np.percentile(db, 10)) if len(db) > 10 else 0.0


def clean(x: np.ndarray, kind: str = "gtcrn", wet: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Один канал → (звук для распознавания, полностью очищенный звук для детектора речи).
    wet — доля очищенного сигнала в распознавании: 0 — только срез гула, 1 — только выход модели."""
    x = highpass(x)
    if kind == "off":
        return x, x
    y = neural(x, kind)
    return wet * y + (1 - wet) * x, y
