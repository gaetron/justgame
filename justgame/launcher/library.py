"""Archivio dei giochi installati (library.json)."""
from __future__ import annotations

import json
import threading

from . import config

_lock = threading.RLock()


def _load() -> dict:
    try:
        data = json.loads(config.LIB_FILE.read_text("utf-8"))
        if isinstance(data, dict) and isinstance(data.get("games"), list):
            return data
    except Exception:
        pass
    return {"games": []}


def _save(data: dict) -> None:
    config.atomic_write(config.LIB_FILE, json.dumps(data, indent=2, ensure_ascii=False))


def all_games() -> list:
    with _lock:
        return list(_load()["games"])


def get(gid: str):
    with _lock:
        for g in _load()["games"]:
            if g.get("id") == gid:
                return g
    return None


def add(rec: dict) -> None:
    with _lock:
        data = _load()
        data["games"].append(rec)
        _save(data)


def update(gid: str, **kw):
    with _lock:
        data = _load()
        for g in data["games"]:
            if g.get("id") == gid:
                g.update(kw)
                _save(data)
                return g
    return None


def remove(gid: str) -> bool:
    with _lock:
        data = _load()
        n = len(data["games"])
        data["games"] = [g for g in data["games"] if g.get("id") != gid]
        if len(data["games"]) != n:
            _save(data)
            return True
    return False
