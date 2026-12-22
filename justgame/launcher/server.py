"""Server HTTP locale (solo libreria standard).

- Interfaccia e API:   http://127.0.0.1:PORTA/
- Ogni gioco:          http://<id>.localhost:PORTA/   (origine separata: salvataggi isolati)
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import config, downloader, library, updater

for _ext, _mt in {
    ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
    ".json": "application/json", ".css": "text/css", ".svg": "image/svg+xml",
    ".webp": "image/webp", ".avif": "image/avif", ".ogg": "audio/ogg", ".oga": "audio/ogg",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".opus": "audio/ogg",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".webmanifest": "application/manifest+json", ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json", ".mp4": "video/mp4", ".webm": "video/webm",
}.items():
    mimetypes.add_type(_mt, _ext)

STATE = {"port": 0, "last_ping": time.time(), "stop": threading.Event(), "server": None}
CHARSET_TYPES = ("application/json", "image/svg+xml", "text/plain", "text/xml", "application/xml",
                 "application/manifest+json")
_headers_cache: dict = {}


def guess_type(path: Path) -> str:
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def sniff_image(data: bytes):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:12] == b"ftypavif":
        return ".avif"
    head = data[:1000].lstrip().lower()
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
        return ".svg"
    return None


def game_meta(gid: str) -> dict:
    p = config.GAMES_DIR / gid / "headers.json"
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {}
    cached = _headers_cache.get(gid)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        data = json.loads(p.read_text("utf-8"))
    except Exception:
        data = {}
    _headers_cache[gid] = (mtime, data)
    return data


def inject_bridge(data: bytes, extra: bytes = b"", prefix: str = "") -> bytes:
    tag = ('<script src="%s/__jg/bridge.js"></script>' % prefix).encode() + extra
    m = re.search(rb"<head[^>]*>", data, re.I)
    if m:
        return data[: m.end()] + tag + data[m.end():]
    m = re.search(rb"<html[^>]*>", data, re.I)
    if m:
        return data[: m.end()] + tag + data[m.end():]
    m = re.match(rb"\s*<!doctype[^>]*>", data, re.I)
    if m:
        return data[: m.end()] + tag + data[m.end():]
    return tag + data


def mod_tags(g: dict, prefix: str = ""):
    """Tag <script>/<link> delle mod attive di un gioco, da inserire nelle sue pagine."""
    tags, names = b"", []
    for mid in g.get("mods", []):
        m = library.get_mod(mid)
        if not m:
            continue
        names.append(m["name"])
        src = "%s/__jg/mod/%s%s" % (prefix, mid, m["ext"])
        if m["ext"] == ".css":
            tags += ('<link rel="stylesheet" href="%s">' % src).encode()
        else:
            early = False
            try:
                with open(config.MODS_DIR / (mid + ".js"), "rb") as f:
                    early = b"@run-at document-start" in f.read(2000)
            except OSError:
                pass
            tags += ('<script %ssrc="%s"></script>' % ("" if early else "defer ", src)).encode()
    return tags, names


def public_game(g: dict, valid=None) -> dict:
    cover_v = 0
    if g.get("cover"):
        try:
            cover_v = int((config.GAMES_DIR / g["id"] / g["cover"]).stat().st_mtime)
        except OSError:
            cover_v = 0
    return {"id": g["id"], "name": g["name"], "url": g.get("url", ""), "entry": g.get("entry", "/"),
            "cover": bool(g.get("cover")) and cover_v > 0, "cover_v": cover_v,
            "added": g.get("added", 0), "size": g.get("size", 0),
            "mods": [m for m in g.get("mods", []) if valid is None or m in valid]}


def safe_join(base: Path, rel: str):
    p = (base / rel).resolve()
    try:
        p.relative_to(base.resolve())
    except ValueError:
        return None
    return p


def resolve_game_file(base: Path, label: str, rest: str):
    """Ritorna ('file', Path) | ('redirect', None) | None."""
    raw = [s for s in rest.split("/") if s not in ("", ".")]
    if ".." in raw:
        return None
    segs = [downloader.sanitize(s) for s in raw]
    p = base.joinpath(label, *segs) if segs else base / label
    try:
        p.resolve().relative_to(base.resolve())
    except ValueError:
        return None
    if p.is_dir():
        if not rest.endswith("/") and segs:
            return ("redirect", None)
        idx = p / "index.html"
        return ("file", idx) if idx.is_file() else None
    if p.is_file():
        return ("file", p)
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "JustGame"

    def log_message(self, *args):  # silenzioso
        pass

    do_GET = lambda self: self.handle_any("GET")      # noqa: E731
    do_HEAD = lambda self: self.handle_any("HEAD")    # noqa: E731
    do_POST = lambda self: self.handle_any("POST")    # noqa: E731

    def send_response(self, code, message=None):
        self._code = code
        super().send_response(code, message)

    def _log_game(self, method: str, gid: str):
        path = unquote(urlsplit(self.path).path)
        if "/__jg/" in path:
            return
        code = getattr(self, "_code", 0)
        print("[%s] %s %s %s %s" % (gid, "!!" if code >= 400 else "  ", code, method, path), flush=True)

    # ---------------------------------------------------------- invio
    def _common(self, game: bool = False):
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "credentialless")
        self.send_header("Cross-Origin-Resource-Policy", "cross-origin" if game else "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")

    def send_bytes(self, data: bytes, ctype: str, code: int = 200, game: bool = False, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._common(game)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, obj, code: int = 200):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", code)

    def send_text(self, code: int, msg: str, game: bool = False):
        self.send_bytes(msg.encode("utf-8"), "text/plain; charset=utf-8", code, game)

    def send_file(self, path: Path, game: bool = False, meta=None, inject: bool = False, extra=None,
                  tags: bytes = b"", prefix: str = ""):
        ctype = (meta or {}).get("ct") or guess_type(path)
        encoding = (meta or {}).get("ce")
        hdrs = dict(extra or {})
        if encoding:
            hdrs["Content-Encoding"] = encoding
        if inject and ctype.startswith("text/html") and not encoding:
            data = inject_bridge(path.read_bytes(), tags, prefix)
            try:
                data.decode("utf-8")
                ctype = "text/html; charset=utf-8"
            except UnicodeDecodeError:
                pass
            self.send_bytes(data, ctype, 200, game, hdrs)
            return
        if ctype in CHARSET_TYPES:
            ctype += "; charset=utf-8"
        st = path.stat()
        size = st.st_size
        etag = '"%x-%x"' % (st.st_mtime_ns, size)
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self._common(game)
            self.end_headers()
            return
        start, end, code = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng and size > 0 and not encoding:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
            if m:
                a, b = m.groups()
                if a == "" and b != "":
                    start = max(0, size - int(b))
                elif a != "":
                    start = int(a)
                    if b:
                        end = min(end, int(b))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
        length = max(0, end - start + 1)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "none" if encoding else "bytes")
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache")
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self._common(game)
        for k, v in hdrs.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    # ---------------------------------------------------------- routing
    def classify_host(self):
        host = (self.headers.get("Host") or "").lower()
        port = str(STATE["port"])
        if host in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return "ui", None
        m = re.fullmatch(r"([a-z0-9-]+)\.localhost:" + port, host)
        if m:
            return "game", m.group(1)
        return None, None

    def handle_any(self, method: str):
        try:
            self._code = 0
            kind, gid = self.classify_host()
            if kind is None:
                return self.send_text(403, "Host non consentito")
            if kind == "ui":
                return self.ui_route(method)
            self.game_route(method, gid)
            return self._log_game(method, gid)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            pass
        except Exception as e:  # noqa: BLE001
            try:
                self.send_json({"error": str(e) or e.__class__.__name__}, 500)
            except Exception:  # noqa: BLE001
                pass

    # ---------------------------------------------------------- giochi
    def game_route(self, method: str, gid: str, path_override=None, prefix: str = ""):
        g = library.get(gid)
        if not g:
            return self.send_text(404, "Gioco non trovato", True)
        sp = urlsplit(self.path)
        path = path_override if path_override is not None else unquote(sp.path)
        STATE["last_ping"] = time.time()
        if method == "POST" and path == "/__jg/save":
            try:
                data = self.read_body(300 * 1024 * 1024)
            except ValueError:
                return self.send_text(413, "Salvataggio troppo grande", True)
            if not data.startswith(b'{"v":1'):
                return self.send_text(400, "Formato non valido", True)
            sdir = config.GAMES_DIR / gid / "saves"
            sdir.mkdir(parents=True, exist_ok=True)
            cur, tmp = sdir / "snapshot.json", sdir / "snapshot.tmp"
            tmp.write_bytes(data)
            if cur.exists():
                os.replace(cur, sdir / "snapshot.bak.json")
            os.replace(tmp, cur)
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if method == "POST" and path == "/__jg/ping":
            try:
                self.read_body(64)
            except Exception:  # noqa: BLE001
                pass
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if method == "POST" and path == "/__jg/log":
            try:
                txt = self.read_body(8192).decode("utf-8", "replace").strip()
            except Exception:  # noqa: BLE001
                txt = ""
            print("[%s] [pagina] %s" % (gid, txt[:600]), flush=True)
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if method not in ("GET", "HEAD"):
            return self.send_text(405, "Metodo non consentito", True)
        if path == "/__jg/save":
            snap = config.GAMES_DIR / gid / "saves" / "snapshot.json"
            if snap.is_file():
                return self.send_bytes(snap.read_bytes(), "application/json; charset=utf-8", 200, True)
            return self.send_text(404, "Nessun salvataggio", True)
        if path == "/__jg/bridge.js":
            js = (config.UI_DIR / "bridge.js").read_text("utf-8").replace(
                "__LAUNCHER__", "/" if prefix else "http://127.0.0.1:%d/" % STATE["port"])
            return self.send_bytes(js.encode("utf-8"), "text/javascript; charset=utf-8", 200, True)
        mm = re.fullmatch(r"/__jg/mod/(m[0-9a-f]{8})\.(js|css)", path)
        if mm:
            mod = library.get_mod(mm.group(1))
            if mod and mod["id"] in g.get("mods", []) and mod["ext"] == "." + mm.group(2):
                p = config.MODS_DIR / (mod["id"] + mod["ext"])
                if p.is_file():
                    ctype = "text/javascript; charset=utf-8" if mm.group(2) == "js" else "text/css; charset=utf-8"
                    return self.send_bytes(p.read_bytes(), ctype, 200, True)
            return self.send_text(404, "Mod non trovata", True)
        base = config.GAMES_DIR / gid / "files"
        label, rest = g["main"], path
        m = re.match(r"/__h/([^/]+)(/.*)?$", path)
        if m:
            label, rest = m.group(1), (m.group(2) or "/")
        found = resolve_game_file(base, label, rest)
        if found is None and not m:
            ref = urlsplit(self.headers.get("Referer", "")).path
            mm = re.match(r"(?:/play/[a-z0-9-]+)?/__h/([^/]+)/", ref)
            if mm:
                found = resolve_game_file(base, mm.group(1), rest)
        if found is None:
            return self.send_text(404, "File non trovato", True)
        if found[0] == "redirect":
            loc = sp.path + "/" + (("?" + sp.query) if sp.query else "")
            self.send_response(301)
            self.send_header("Location", loc)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        fpath = found[1]
        rel = fpath.relative_to(base).as_posix()
        meta = game_meta(gid).get(rel)
        tags = b""
        if fpath.suffix.lower() in (".html", ".htm") and \
                self.headers.get("Sec-Fetch-Dest", "document") not in ("iframe", "frame"):
            tags, names = mod_tags(g, prefix)
            if names:
                print("[%s] mod attive: %s" % (gid, ", ".join(names)), flush=True)
        extra = None
        if prefix and fpath.suffix.lower() in (".html", ".htm"):
            extra = {"Set-Cookie": "jg_game=%s; Path=/; SameSite=Lax" % gid}
        self.send_file(fpath, game=True, meta=meta, inject=True, tags=tags, prefix=prefix, extra=extra)

    # ---------------------------------------------------------- interfaccia
    def ui_route(self, method: str):
        sp = urlsplit(self.path)
        path = unquote(sp.path)
        q = parse_qs(sp.query)
        port = STATE["port"]
        pm = re.match(r"^/play/([a-z0-9-]+)(/.*)?$", path)
        if pm:                                   # i giochi stanno sotto /play/<id>/ (stessa origine, stessa finestra)
            pgid, rest = pm.group(1), pm.group(2)
            if rest is None:
                self.send_response(301)
                self.send_header("Location", "/play/%s/" % pgid)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.game_route(method, pgid, rest, "/play/" + pgid)
            return self._log_game(method, pgid)
        if method == "POST":
            if self.headers.get("X-JG") != STATE["token"]:
                return self.send_json({"error": "Richiesta non consentita"}, 403)
            origin = self.headers.get("Origin")
            if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                return self.send_json({"error": "Origine non consentita"}, 403)
        if path in ("/", "/index.html"):
            page = (config.UI_DIR / "index.html").read_text("utf-8")
            tok = STATE["token"] if self.headers.get("Sec-Fetch-Dest", "document") == "document" else ""
            page = page.replace("<head>", '<head><meta name="jg-token" content="%s">' % tok, 1)
            return self.send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
        if path.startswith("/__jg/ui/"):
            p = safe_join(config.UI_DIR, path[len("/__jg/ui/"):])
            if p and p.is_file():
                return self.send_file(p)
            return self.send_text(404, "Non trovato")
        if path.startswith("/__jg/cover/"):
            g = library.get(path[len("/__jg/cover/"):])
            if g and g.get("cover"):
                p = config.GAMES_DIR / g["id"] / g["cover"]
                if p.is_file():
                    return self.send_file(p, extra={"Content-Security-Policy": "sandbox"})
            return self.send_text(404, "Nessuna copertina")
        if path.startswith("/__jg/jobcover/"):
            job = downloader.JOBS.get(path[len("/__jg/jobcover/"):])
            if job and job.early_cover:
                p = job.files_dir / job.early_cover.replace("/", os.sep)
                if p.is_file():
                    return self.send_file(p, extra={"Content-Security-Policy": "sandbox"})
            return self.send_text(404, "Nessuna copertina")
        if path.startswith("/__jg/api/"):
            return self.api(method, path[len("/__jg/api/"):], q)
        if method in ("GET", "HEAD") and not path.startswith("/__jg/"):
            # percorso assoluto (/assets/x.png) richiesto da un gioco: lo cerco nel gioco in corso
            fgid = None
            fm = re.match(r"/play/([a-z0-9-]+)/", urlsplit(self.headers.get("Referer", "")).path)
            if fm:
                fgid = fm.group(1)
            else:
                cm = re.search(r"(?:^|;\s*)jg_game=([a-z0-9-]+)", self.headers.get("Cookie", ""))
                if cm:
                    fgid = cm.group(1)
            if fgid and library.get(fgid):
                self.game_route(method, fgid, path, "/play/" + fgid)
                return self._log_game(method, fgid)
        return self.send_text(404, "Non trovato")

    # ---------------------------------------------------------- API
    def read_body(self, limit: int = 20 * 1024 * 1024) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("File troppo grande")
        return self.rfile.read(n) if n else b""

    def body_json(self) -> dict:
        raw = self.read_body(1024 * 1024)
        try:
            data = json.loads(raw or b"{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def set_cover(self, gid: str, data: bytes):
        g = library.get(gid)
        if not g:
            return self.send_json({"error": "Gioco non trovato"}, 404)
        ext = sniff_image(data)
        if not ext:
            return self.send_json({"error": "Il file non è un'immagine supportata (PNG, JPG, WEBP, GIF, SVG)."}, 400)
        folder = config.GAMES_DIR / gid
        for old in folder.glob("cover.*"):
            try:
                old.unlink()
            except OSError:
                pass
        name = "cover" + ext
        (folder / name).write_bytes(data)
        library.update(gid, cover=name)
        return self.send_json({"ok": True})

    def api(self, method: str, name: str, q: dict):
        if name == "ping":
            STATE["last_ping"] = time.time()
            return self.send_json({"ok": True})
        if name == "library" and method == "GET":
            all_mods = library.mods()
            valid = {m["id"] for m in all_mods}
            return self.send_json({"games": [public_game(g, valid) for g in library.all_games()],
                                   "shelves": library.shelves(), "mods": all_mods,
                                   "version": config.version()})
        if name == "job" and method == "GET":
            job = downloader.JOBS.get((q.get("id") or [""])[0])
            if not job:
                return self.send_json({"error": "Operazione non trovata"}, 404)
            return self.send_json(job.to_dict())
        if name == "jobs" and method == "GET":
            now = time.time()
            for k in list(downloader.JOBS):
                j = downloader.JOBS[k]
                if j.acked and now - j.finished_at > 60:
                    downloader.JOBS.pop(k, None)
            return self.send_json({"jobs": [j.to_dict() for j in list(downloader.JOBS.values()) if not j.acked]})
        if name == "tools" and method == "GET":
            items = []
            if config.TOOLS_DIR.is_dir():
                for p in sorted(config.TOOLS_DIR.iterdir()):
                    if p.name.startswith(("_", ".")) or p.suffix.lower() in (".txt", ".md"):
                        continue
                    items.append({"name": p.stem})
            return self.send_json({"tools": items})
        if name == "update/check" and method == "GET":
            return self.send_json(updater.check())
        if name == "config" and method == "GET":
            c = config.load()
            return self.send_json({"update_repo": c.get("update_repo", ""),
                                   "update_branch": c.get("update_branch", "main")})
        if method != "POST":
            return self.send_json({"error": "Non trovato"}, 404)

        if name == "layout":
            return self.send_json({"shelves": library.set_layout(self.body_json().get("shelves"))})
        if name == "jobs/ack":
            job = downloader.JOBS.get(str(self.body_json().get("id", "")))
            if job and job.state != "running":
                job.acked = True
            return self.send_json({"ok": True})
        if name == "mod/upload":
            gid = (q.get("id") or [""])[0]
            fname = (q.get("name") or ["mod.js"])[0]
            g = library.get(gid)
            if not g:
                return self.send_json({"error": "Gioco non trovato"}, 404)
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".js", ".css"):
                return self.send_json({"error": "Sono ammessi solo file .js o .css."}, 400)
            try:
                data = self.read_body(5 * 1024 * 1024)
            except ValueError:
                return self.send_json({"error": "File troppo grande (massimo 5 MB)."}, 400)
            try:
                data.decode("utf-8-sig")
            except UnicodeDecodeError:
                return self.send_json({"error": "Il file non è un testo valido (UTF-8)."}, 400)
            if not data.strip():
                return self.send_json({"error": "Il file è vuoto."}, 400)
            sha = hashlib.sha256(data).hexdigest()
            mod = library.find_mod_by_sha(sha)
            if not mod:
                mid = "m" + secrets.token_hex(4)
                config.MODS_DIR.mkdir(parents=True, exist_ok=True)
                (config.MODS_DIR / (mid + ext)).write_bytes(data)
                label = re.sub(r"\s+", " ", os.path.splitext(os.path.basename(fname))[0]).strip()[:60] or "Mod"
                mod = {"id": mid, "name": label, "ext": ext, "size": len(data), "sha": sha, "added": int(time.time())}
                library.add_mod(mod)
            cur = list(g.get("mods", []))
            if mod["id"] not in cur:
                cur.append(mod["id"])
            library.set_game_mods(gid, cur)
            return self.send_json({"ok": True, "mod": mod})
        if name == "mod/set":
            body = self.body_json()
            res = library.set_game_mods(str(body.get("id", "")), body.get("mods"))
            if res is None:
                return self.send_json({"error": "Gioco non trovato"}, 404)
            return self.send_json({"mods": res})
        if name == "launch":
            g = library.get(str(self.body_json().get("id", "")))
            if not g:
                return self.send_json({"error": "Gioco non trovato"}, 404)
            url = "http://%s.localhost:%d%s" % (g["id"], STATE["port"], quote(g.get("entry", "/"), safe="/"))
            base = STATE.get("app_base")
            if base:
                try:
                    subprocess.Popen(base + ["--app=" + url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return self.send_json({"mode": "window"})
                except OSError:
                    pass
            return self.send_json({"mode": "navigate", "url": url})
        if name == "add":
            body = self.body_json()
            url = str(body.get("url", "")).strip()
            if url and "://" not in url:
                url = "https://" + url
            if not re.match(r"^https?://[^\s/]+", url, re.I):
                return self.send_json({"error": "Inserisci un URL valido (http o https)."}, 400)
            job = downloader.start_job(url, str(body.get("shelf") or "") or None)
            return self.send_json({"job": job.id})
        if name == "cancel":
            job = downloader.JOBS.get(str(self.body_json().get("job", "")))
            if job:
                job.cancel()
            return self.send_json({"ok": True})
        if name == "delete":
            gid = str(self.body_json().get("id", ""))
            if library.get(gid) and re.fullmatch(r"[a-z0-9-]+", gid):
                library.remove(gid)
                shutil.rmtree(config.GAMES_DIR / gid, ignore_errors=True)
            return self.send_json({"ok": True})
        if name == "rename":
            body = self.body_json()
            new = re.sub(r"\s+", " ", str(body.get("name", ""))).strip()[:60]
            if not new:
                return self.send_json({"error": "Il nome non può essere vuoto."}, 400)
            library.update(str(body.get("id", "")), name=new)
            return self.send_json({"ok": True})
        if name == "cover":
            try:
                data = self.read_body(15 * 1024 * 1024)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 400)
            return self.set_cover((q.get("id") or [""])[0], data)
        if name == "cover_url":
            body = self.body_json()
            url = str(body.get("url", "")).strip()
            if not re.match(r"^https?://", url, re.I):
                return self.send_json({"error": "Inserisci un URL immagine valido."}, 400)
            try:
                with downloader.http_open(url, timeout=20) as r:
                    data = r.read(15 * 1024 * 1024 + 1)
            except Exception as e:  # noqa: BLE001
                return self.send_json({"error": f"Impossibile scaricare l'immagine ({e})."}, 400)
            if len(data) > 15 * 1024 * 1024:
                return self.send_json({"error": "Immagine troppo grande."}, 400)
            return self.set_cover(str(body.get("id", "")), data)
        if name == "config":
            body = self.body_json()
            repo = str(body.get("update_repo", "")).strip()
            if repo and not updater.REPO_RE.match(repo):
                return self.send_json({"error": "Usa il formato utente/repo."}, 400)
            branch = str(body.get("update_branch", "main")).strip() or "main"
            if not re.fullmatch(r"[\w./-]+", branch):
                return self.send_json({"error": "Nome del branch non valido."}, 400)
            config.save(update_repo=repo, update_branch=branch)
            return self.send_json({"ok": True})
        if name == "update/apply":
            return self.send_json(updater.apply())
        if name == "quit":
            self.send_json({"ok": True})
            STATE["stop"].set()
            return
        return self.send_json({"error": "Non trovato"}, 404)


def create(port: int):
    ThreadingHTTPServer.allow_reuse_address = (os.name != "nt")
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer.request_queue_size = 128
    srv, last = None, None
    for p in ([port + i for i in range(20)] if port else []) + [0]:
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError as e:
            last = e
    if srv is None:
        raise RuntimeError(f"Impossibile avviare il server locale: {last}")
    STATE["port"] = srv.server_address[1]
    STATE["token"] = secrets.token_urlsafe(16)
    STATE["server"] = srv
    return srv
