"""Controllo versione e aggiornamento da GitHub.

Serve un repository con un file VERSION nella radice del branch (es. "1.0.1").
Si imposta da interfaccia (sidebar -> Aggiornamenti) oppure in config.json ("update_repo").
"""
from __future__ import annotations

import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import config

UA = "just-game-updater"
REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
# Cosa viene sovrascritto durante l'aggiornamento (giochi, library.json, config.json restano intatti)
UPDATE_ITEMS = ("main.py", "VERSION", "launcher", "ui", "tools", "assets", "README.md",
                "install.sh", "uninstall.sh")


def parse_ver(s: str) -> tuple:
    nums = [int(n) for n in re.findall(r"\d+", s or "")][:4]
    return tuple(nums) or (0,)


def _get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def check() -> dict:
    cfg = config.load()
    repo = (cfg.get("update_repo") or "").strip()
    branch = (cfg.get("update_branch") or "main").strip() or "main"
    res = {"current": config.version(), "latest": None, "newer": False,
           "configured": bool(repo), "repo": repo, "error": None}
    if not repo:
        return res
    if not REPO_RE.match(repo):
        res["error"] = "Repository non valida: usa il formato utente/repo."
        return res
    try:
        txt = _get(f"https://raw.githubusercontent.com/{repo}/{branch}/VERSION").decode("utf-8", "replace")
        latest = txt.strip().splitlines()[0].strip()
        res["latest"] = latest
        res["newer"] = parse_ver(latest) > parse_ver(res["current"])
    except Exception as e:  # noqa: BLE001
        res["error"] = f"Impossibile controllare gli aggiornamenti ({e})."
    return res


def apply() -> dict:
    info = check()
    if not info["configured"]:
        return {"ok": False, "message": "Imposta prima la repository degli aggiornamenti."}
    if info["error"]:
        return {"ok": False, "message": info["error"]}
    if not info["newer"]:
        return {"ok": False, "message": "Hai già l'ultima versione."}
    cfg = config.load()
    repo, branch = cfg["update_repo"].strip(), (cfg.get("update_branch") or "main").strip() or "main"
    tmp = Path(tempfile.mkdtemp(prefix="justgame-upd-"))
    try:
        data = _get(f"https://codeload.github.com/{repo}/zip/refs/heads/{branch}", timeout=90)
        zpath = tmp / "u.zip"
        zpath.write_bytes(data)
        with zipfile.ZipFile(zpath) as z:
            z.extractall(tmp / "x")
        tops = [p for p in (tmp / "x").iterdir() if p.is_dir()]
        if len(tops) != 1:
            return {"ok": False, "message": "Archivio dell'aggiornamento non riconosciuto."}
        src = tops[0]
        if not (src / "main.py").is_file():
            return {"ok": False, "message": "L'archivio non contiene just game (manca main.py)."}
        for item in UPDATE_ITEMS:
            s = src / item
            d = config.APP_DIR / item
            if s.is_dir():
                shutil.copytree(s, d, dirs_exist_ok=True)
            elif s.is_file():
                shutil.copy2(s, d)
        return {"ok": True, "message": f"Aggiornato alla versione {info['latest']}. Riavvia just game."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": f"Aggiornamento non riuscito ({e})."}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
