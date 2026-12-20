"""Archivio dei giochi (library.json) e delle mensole su cui sono disposti."""
from __future__ import annotations

import json
import re
import secrets
import threading

from . import config

_lock = threading.RLock()
_SID = re.compile(r"[A-Za-z0-9_-]{1,24}")


def _normalize(data: dict) -> dict:
    """Garantisce che ogni gioco sia in una sola mensola e che esista almeno una mensola."""
    games = [g for g in data.get("games", []) if isinstance(g, dict) and g.get("id")]
    ids = [g["id"] for g in games]
    idset = set(ids)
    shelves, seen, used = [], set(), set()
    raw = data.get("shelves") if isinstance(data.get("shelves"), list) else []
    for s in raw:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or "")
        if not _SID.fullmatch(sid) or sid in used:
            sid = "s" + secrets.token_hex(3)
        used.add(sid)
        lst = []
        for gid in (s.get("games") if isinstance(s.get("games"), list) else []):
            if isinstance(gid, str) and gid in idset and gid not in seen:
                lst.append(gid)
                seen.add(gid)
        shelves.append({"id": sid, "name": str(s.get("name", ""))[:40], "games": lst})
    if not shelves:
        shelves = [{"id": "s1", "name": "", "games": []}]
    shelves[0]["games"].extend(i for i in ids if i not in seen)
    data["games"] = games
    data["shelves"] = shelves
    return data


def _load() -> dict:
    try:
        data = json.loads(config.LIB_FILE.read_text("utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    return _normalize(data)


def _save(data: dict) -> None:
    config.atomic_write(config.LIB_FILE, json.dumps(data, indent=2, ensure_ascii=False))


def all_games() -> list:
    with _lock:
        return list(_load()["games"])


def shelves() -> list:
    with _lock:
        return _load()["shelves"]


def get(gid: str):
    with _lock:
        for g in _load()["games"]:
            if g.get("id") == gid:
                return g
    return None


def add(rec: dict, shelf_id=None) -> None:
    with _lock:
        data = _load()
        data["games"].append(rec)
        target = next((s for s in data["shelves"] if s["id"] == shelf_id), data["shelves"][0])
        target["games"].append(rec["id"])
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
        for s in data["shelves"]:
            s["games"] = [x for x in s["games"] if x != gid]
        if len(data["games"]) != n:
            _save(data)
            return True
    return False


def set_layout(shelves_in) -> list:
    with _lock:
        data = _load()
        if isinstance(shelves_in, list):
            data["shelves"] = [s for s in shelves_in[:50] if isinstance(s, dict)]
        data = _normalize(data)
        _save(data)
        return data["shelves"]
