"""Скачивает модели очистки звука (sherpa-onnx, k2-fsa) в .models и сверяет контрольные суммы."""
import hashlib

import httpx

from .. import clean

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/"
SHA = {"gtcrn_simple.onnx": "e77603ac0c23dac3227dd2d7135b3a585cbee2679048aecfa886657d3ae1b534",
       "dpdfnet_baseline.onnx": "debaf0e8893479fca91b8b4c1eae8db195aa8980ccc9012f5809fde2b738151a",
       "dpdfnet2.onnx": "ce35d6025fc71df0ef10d1540e1b7916837bbfe5f6896deb744508d2cad487a9"}

if __name__ == "__main__":
    clean.MODELS.mkdir(parents=True, exist_ok=True)
    for name in clean.KINDS.values():
        p = clean.MODELS / name
        if not p.exists():
            r = httpx.get(BASE + name, follow_redirects=True, timeout=120)
            r.raise_for_status()
            if hashlib.sha256(r.content).hexdigest() != SHA[name]:
                raise SystemExit(f"{name}: контрольная сумма не совпала, файл не сохранён")
            p.write_bytes(r.content)
        print("готово:", p)
