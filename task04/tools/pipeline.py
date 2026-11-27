"""Полный прогон «от и до»: обучение, калибровка и проверка всех узлов одной командой.

    python tools/pipeline.py                     # всё, что есть на этой машине
    RESD_DIR=… DIALOGS_DIR=… SAMPLE_AUDIO=… python tools/pipeline.py

Этапы (недоступные пропускаются с причиной, а не падают):
 1. Модульные тесты (в т. ч. с эмуляцией LLM, распознавания, эмоций, SMTP, HTTP-API).
 2. Обучение классификатора тем + кросс-проверка на обучающих примерах (5 блоков).
 3. Учебная выборка команды для дашборда: пересборка и сверка, что генератор детерминирован.
 4. Калибровка порогов голоса на RESD (RESD_DIR с train.parquet/test.parquet).
 5. Эталон: факты C3–C5 и темы на учебных диалогах.
 6. Отложенная выборка: понимание текста на 10 новых диалогах.
 7. Голос на 30 размеченных диалогах (DIALOGS_DIR): распознавание, роли в моно, эмоции.
 8. Сквозной прогон записи (SAMPLE_AUDIO): запись → разбор → письмо, время узлов.
Итог пишется в pipeline_report.md.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PY = sys.executable
rows = []


def stage(name):
    def wrap(fn):
        t = time.time()
        try:
            status, detail = fn()
        except Exception as e:  # этап не должен ронять весь прогон
            status, detail = "ошибка", f"{type(e).__name__}: {e}"
        rows.append((name, status, detail, round(time.time() - t, 1)))
        print(f"[{status:^9}] {name}: {detail} ({rows[-1][3]} с)", flush=True)
        return fn
    return wrap


def sh(*args, env=None):
    r = subprocess.run([PY, *args], cwd=ROOT, capture_output=True, text=True, env={**os.environ, **(env or {})})
    return r.returncode, r.stdout + r.stderr


@stage("1. Модульные тесты")
def _():
    code, out = sh("-m", "unittest", "discover", "tests")
    ran = next((l for l in out.splitlines() if l.startswith("Ran ")), "")
    return ("ок" if code == 0 else "провал"), f"{ran}; {'OK' if code == 0 else out.strip().splitlines()[-1]}"


@stage("2. Классификатор тем: обучение и кросс-проверка")
def _():
    from signal_review import nlp, topics
    from signal_review.data import load
    ex = load("topics_train.json")["examples"]
    topics._model.cache_clear()
    kind, _m = topics._model()
    if kind != "sklearn":
        return "пропуск", "нет scikit-learn: работает запасной классификатор по ключевым словам"
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold, cross_val_score
    from sklearn.pipeline import make_pipeline
    X, y = [nlp.norm(t) for _, t in ex], [l for l, _ in ex]
    clf = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True), LogisticRegression(max_iter=2000, C=5))
    folds = min(5, min(y.count(c) for c in set(y)))
    acc = cross_val_score(clf, X, y, cv=StratifiedKFold(folds, shuffle=True, random_state=0)).mean()
    return "ок", f"{len(ex)} примеров, {len(set(y))} тем, кросс-проверка ({folds} блоков): точность {acc:.0%}"


@stage("3. Данные дашборда: детерминированная пересборка")
def _():
    path = ROOT / "data" / "team.json"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    code, out = sh("tools/gen_team.py")
    after = hashlib.sha256(path.read_bytes()).hexdigest()
    if code:
        return "провал", out.strip()[-200:]
    return ("ок" if before == after else "внимание"), ("совпадает с закоммиченной (seed 2911)" if before == after else "файл изменился — проверьте генератор") + f"; {out.strip()}"


@stage("4. Калибровка голоса на RESD")
def _():
    d = os.environ.get("RESD_DIR")
    if not d or not (Path(d) / "train.parquet").exists():
        return "пропуск", "задайте RESD_DIR (Aniemore/resd_annotated: train.parquet, test.parquet)"
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        return "пропуск", "нужен pyarrow"
    code, out = sh("tools/calibrate_voice.py", f"{d}/train.parquet", f"{d}/test.parquet")
    if code:
        return "провал", out.strip()[-300:]
    th = json.loads((ROOT / "data" / "voice_thresholds.json").read_text("utf-8"))
    up = th["calibration"]["test_at_threshold"]["up"]
    return "ок", f"порог ±{th['db_up']} дБ; восклицание на test: точность {up['precision']}, F1 {up['f1']}"


@stage("5. Эталон: факты C3–C5 и темы")
def _():
    from signal_review import evaluate
    line = next(l for l in evaluate.run(["local"]).splitlines() if l.startswith("| local"))
    cells = [c.strip() for c in line.strip("|").split("|")]
    return "ок", f"темы {cells[1]}, C3 {cells[2]}, C4 {cells[3]}, C5 {cells[4]}, всего {cells[5]}"


@stage("6. Отложенная выборка: понимание текста")
def _():
    sys.path.insert(0, str(ROOT / "tools"))
    import eval_heldout
    r = eval_heldout.run("local")
    return "ок", f"всего {r['total']}: " + ", ".join(f"{k} {v}" for k, v in r["score"].items())


@stage("7. Голос на 30 размеченных диалогах")
def _():
    d = os.environ.get("DIALOGS_DIR")
    if not d or not (Path(d) / "selection.json").exists():
        return "пропуск", "задайте DIALOGS_DIR (tools/eval_dialogs.py: selection.json + wavs/)"
    out_dir = tempfile.mkdtemp()
    code, out = sh("tools/eval_dialogs.py", d, "--out", out_dir)
    if code:
        return "провал", out.strip()[-300:]
    r = json.loads((Path(out_dir) / "result.json").read_text("utf-8"))
    anger = next(v for k, v in r["emotion"].items() if "злость" in k)
    return "ок", f"WER {r['wer']:.1%}, роли в моно {r['monoRoleAccuracy']:.0%}, злость: точность {anger['precision']}, полнота {anger['recall']}"


@stage("8. Сквозной прогон записи")
def _():
    a = os.environ.get("SAMPLE_AUDIO")
    if not a or not Path(a).exists():
        return "пропуск", "задайте SAMPLE_AUDIO (mp3/wav звонка)"
    from signal_review import audio
    if not audio.available()["asr"]:
        return "пропуск", "нет модели распознавания (GigaAM или whisper)"
    out_dir = tempfile.mkdtemp()
    code, out = sh("tools/e2e.py", a, "--out", out_dir)
    if code:
        return "провал", out.strip()[-300:]
    lines = [l for l in out.splitlines() if l.startswith(("Распознавание", "Тема", "Время"))]
    return "ок", " · ".join(lines)


report = ["# Полный прогон SkyNet Signal", "", f"Python {sys.version.split()[0]} · {time.strftime('%d.%m.%Y %H:%M')}", "",
          "| Этап | Статус | Результат | Время, с |", "|---|---|---|---|"] + [f"| {n} | {s} | {d} | {t} |" for n, s, d, t in rows]
(ROOT / "pipeline_report.md").write_text("\n".join(report) + "\n", "utf-8")
bad = [r for r in rows if r[1] in ("провал", "ошибка")]
print(f"\nОтчёт: {ROOT / 'pipeline_report.md'} · этапов {len(rows)}, с ошибками {len(bad)}")
sys.exit(1 if bad else 0)
