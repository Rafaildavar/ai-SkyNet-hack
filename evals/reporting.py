"""Публикация только полностью записанных отчётов."""
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_file(path, content):
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete_on_close=False) as f:
        f.write(content)
        f.close()
        Path(f.name).replace(path)
