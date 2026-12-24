"""Проверка речевого этапа на учебных записях с известным текстом: ошибки распознавания, роли и громкость реплик.

    python -m signal_service.tools.check_calls [gtcrn|dpdfnet|dpdfnet2|off|auto ...]
"""
import json
import sys

from .. import config, speech
from . import mock_crm as m
from .bench_denoise import edits, norm

if __name__ == "__main__":
    m.prepare()
    ds = {d["id"]: d for d in json.loads((config.REPO / "task04/data/dialogs.json").read_text("utf-8"))} if isinstance(json.loads((config.REPO / "task04/data/dialogs.json").read_text("utf-8")), list) \
        else {d["id"]: d for d in json.loads((config.REPO / "task04/data/dialogs.json").read_text("utf-8"))["dialogs"]}
    for kind in sys.argv[1:] or ["off", "auto"]:
        for ext, did, *_, mode, dirt in m.CALLS:
            turns, au, spent = speech.run(str(m.DIR / f"{ext}.wav"), {**config.DEFAULTS, "denoise": kind}, 0 if mode == "stereo" else None)
            ref = ds[did]["turns"]
            words = {w: (sum((norm(t["text"]) for t in ref if t["role"] == w), []), sum((norm(t["text"]) for t in turns if t["role"] == w), [])) for w in "oc"}
            wer = 100 * sum(edits(*v) for v in words.values()) / sum(len(v[0]) for v in words.values())
            loud = {t["id"] if "id" in t else f"T{i}": t["d_db"] for i, t in enumerate(turns, 1) if t["role"] == "c"} if did in m.LOUD else ""
            print(f"{kind:9} {ext} {mode} {dirt or 'чисто'}: ошибок по словам и ролям {wer:.1f}%, реплик {len(turns)}/{len(ref)}, {spent}", loud, flush=True)
