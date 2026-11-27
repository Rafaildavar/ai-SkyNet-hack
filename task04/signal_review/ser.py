"""Нейросетевое распознавание эмоций по голосу (SER): wav2vec2-xlsr-53, дообученная на русской речи.

Модель: Aniemore/wav2vec2-xlsr-53-russian-emotion-recognition (MIT), 7 классов: злость, отвращение,
энтузиазм, страх, радость, нейтраль, грусть. Архитектура повторена здесь (Wav2Vec2 из transformers +
среднее по времени + два линейных слоя) — код из репозитория модели не исполняется, берутся только веса.

Модуль необязательный: если нет torch/transformers или папки с весами (SER_MODEL_DIR в .env),
разбор работает на правилах громкости и словах.
"""
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

LABELS_RU = {"anger": "злость", "disgust": "отвращение", "enthusiasm": "энтузиазм", "fear": "тревога",
             "happiness": "радость", "neutral": "нейтрально", "sadness": "грусть"}
# как эмоция модели ложится на шкалу разбора: 1 — возбуждение, -1 — пониженный голос, 0 — ровно
LEVEL = {"anger": 1, "disgust": 1, "enthusiasm": 1, "happiness": 1, "fear": -1, "sadness": -1, "neutral": 0}
NEGATIVE = {"anger", "disgust", "fear", "sadness"}


def model_dir() -> Path | None:
    p = os.environ.get("SER_MODEL_DIR")
    return Path(p) if p and (Path(p) / "model.safetensors").exists() else None


@lru_cache
def _load():
    import torch
    from safetensors.torch import load_file
    from torch import nn
    from transformers import Wav2Vec2Config, Wav2Vec2Model

    d = model_dir()
    cfg = Wav2Vec2Config.from_pretrained(d)

    class Head(nn.Module):
        def __init__(self):
            super().__init__()
            self.dense = nn.Linear(cfg.hidden_size, cfg.hidden_size)
            self.out_proj = nn.Linear(cfg.hidden_size, cfg.num_labels)

        def forward(self, x):
            return self.out_proj(torch.tanh(self.dense(x)))

    class SER(nn.Module):
        def __init__(self):
            super().__init__()
            self.wav2vec2 = Wav2Vec2Model(cfg)
            self.classifier = Head()

        def forward(self, x):
            return self.classifier(self.wav2vec2(x).last_hidden_state.mean(dim=1))

    m = SER()
    state = load_file(str(d / "model.safetensors"))
    missing, unexpected = m.load_state_dict(state, strict=False)
    if [k for k in missing if not k.startswith("wav2vec2.masked_spec_embed")]:
        raise RuntimeError(f"веса модели не совпали: {missing[:5]}")
    dev = "mps" if torch.backends.mps.is_available() else "cpu"
    m.eval().to(dev)
    labels = [cfg.id2label[i] for i in range(cfg.num_labels)]
    return m, labels, dev


def available() -> bool:
    if not model_dir():
        return False
    try:
        import torch  # noqa: F401
        import transformers  # noqa: F401
        return True
    except Exception:
        return False


def predict(pcm16k: np.ndarray) -> dict | None:
    """Вероятности 7 эмоций для куска речи 16 кГц (обрезается до 12 с, короче 0,5 с — не оцениваем)."""
    if len(pcm16k) < 8000 or not available():
        return None
    import torch
    m, labels, dev = _load()
    x = pcm16k[: 16000 * 12].astype(np.float32)
    x = (x - x.mean()) / (x.std() + 1e-7)  # как Wav2Vec2FeatureExtractor(do_normalize=True)
    with torch.no_grad():
        p = torch.softmax(m(torch.from_numpy(x)[None].to(dev)), dim=-1)[0].cpu().numpy()
    return {lab: round(float(v), 3) for lab, v in zip(labels, p)}


def summarize(probs: dict | None) -> dict | None:
    if not probs:
        return None
    top = max(probs, key=probs.get)
    return {"top": top, "topRu": LABELS_RU[top], "p": probs[top], "level": LEVEL[top],
            "negative": round(sum(v for k, v in probs.items() if k in NEGATIVE), 3)}
