"""Percorsi, configurazione e versione di just game."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
GAMES_DIR = APP_DIR / "games"
TOOLS_DIR = APP_DIR / "tools"
UI_DIR = APP_DIR / "ui"
DATA_DIR = APP_DIR / "data"
MODS_DIR = APP_DIR / "mods"
LIB_FILE = APP_DIR / "library.json"
CFG_FILE = APP_DIR / "config.json"
VERSION_FILE = APP_DIR / "VERSION"

DEFAULTS = {
    "port": 8765,
    "update_repo": "gaetron/justgame",
    "update_branch": "main",
}

_lock = threading.Lock()


def ensure_dirs() -> None:
    for d in (GAMES_DIR, TOOLS_DIR, DATA_DIR, MODS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CFG_FILE.read_text("utf-8")))
    except Exception:
        pass
    return cfg


def save(**kw) -> dict:
    with _lock:
        cfg = load()
        cfg.update(kw)
        atomic_write(CFG_FILE, json.dumps(cfg, indent=2, ensure_ascii=False))
        return cfg


def version() -> str:
    try:
        line = VERSION_FILE.read_text("utf-8").strip().splitlines()[0].strip()
        return line or "0.0.0"
    except Exception:
        return "0.0.0"
