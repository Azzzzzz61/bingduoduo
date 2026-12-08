import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/cache"
MANIFEST = ROOT / "data/manifest/reports.json"
CONFIG = json.loads((ROOT / "config/pilot.json").read_text())


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def save_text(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        f.write(body)
    os.replace(f.name, path)


def save_json(path, data):
    save_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def pdf_path(row):
    return CACHE / "pdf" / (row["announcement_id"] + ".pdf")
