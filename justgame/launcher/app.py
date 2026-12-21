"""Avvio: server locale + finestra dell'interfaccia."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import config, server


def is_android() -> bool:
    return ("TERMUX_VERSION" in os.environ or "ANDROID_ROOT" in os.environ
            or os.path.exists("/system/build.prop"))


def find_browser():
    """Cerca un browser basato su Chromium per aprire una finestra senza barre (--app)."""
    if os.name == "nt":
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
            root = os.environ.get(env)
            if not root:
                continue
            for rel in ("Microsoft/Edge/Application/msedge.exe",
                        "Google/Chrome/Application/chrome.exe",
                        "BraveSoftware/Brave-Browser/Application/brave.exe",
                        "Chromium/Application/chrome.exe"):
                p = Path(root) / rel
                if p.exists():
                    return str(p)
        return None
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "microsoft-edge", "microsoft-edge-stable", "brave-browser", "vivaldi"):
        p = shutil.which(name)
        if p:
            return p
    for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
              "/Applications/Chromium.app/Contents/MacOS/Chromium"):
        if os.path.exists(p):
            return p
    return None


def is_snap(exe: str) -> bool:
    """Chromium/Chrome da snap non può usare un profilo fuori dalla home (es. /opt)."""
    try:
        if "/snap/" in os.path.realpath(exe):
            return True
        with open(exe, "rb") as f:
            return b"/snap/" in f.read(4096)
    except OSError:
        return False


def open_ui(url: str):
    """Apre l'interfaccia. Ritorna il processo della finestra (se controllabile) oppure None."""
    if is_android():
        opener = shutil.which("termux-open-url")
        try:
            if opener:
                subprocess.Popen([opener, url])
            elif shutil.which("am"):
                subprocess.Popen(["am", "start", "-a", "android.intent.action.VIEW", "-d", url],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
        return None
    exe = find_browser()
    if exe:
        args = [exe, f"--app={url}", "--no-first-run", "--no-default-browser-check",
                "--window-size=1280,800", "--autoplay-policy=no-user-gesture-required"]
        if not is_snap(exe):
            profile = config.DATA_DIR / "browser-profile"
            profile.mkdir(parents=True, exist_ok=True)
            args.append(f"--user-data-dir={profile}")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")
        server.STATE["app_base"] = [a for a in args if not a.startswith("--app=")]
        try:
            return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass
    return None


def run() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(prog="just game")
    ap.add_argument("--port", type=int, default=0, help="porta del server locale")
    ap.add_argument("--no-browser", action="store_true", help="non aprire la finestra")
    args = ap.parse_args()

    config.ensure_dirs()
    cfg = config.load()
    srv = server.create(args.port or int(cfg.get("port") or 8765))
    port = server.STATE["port"]
    if port != cfg.get("port"):
        config.save(port=port)
    url = f"http://127.0.0.1:{port}/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"just game {config.version()} - in ascolto su {url}")
    print("Premi Ctrl+C per chiudere.")

    proc = None if args.no_browser else open_ui(url)
    server.STATE["last_ping"] = time.time()
    try:
        while not server.STATE["stop"].is_set():
            time.sleep(0.5)
            # finestra dedicata chiusa e nessun segnale dall'interfaccia: esco
            if proc is not None and proc.poll() is not None:
                if time.time() - server.STATE["last_ping"] > 20:
                    break
    except KeyboardInterrupt:
        pass
    srv.shutdown()
    return 0
