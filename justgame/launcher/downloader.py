"""Scarica un webgame (pagina + asset) per usarlo offline.

Due modalità, la seconda si attiva da sola:
  1. Browser headless (Playwright, opzionale): cattura anche gli asset caricati da JS.
  2. Modalità base (solo libreria standard): legge HTML/CSS/JS e segue i riferimenti.
In entrambi i casi alla fine i collegamenti assoluti vengono riscritti per l'uso offline.
"""
from __future__ import annotations

import html as htmllib
import json
import os
import re
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from . import config, library

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0.0.0 Safari/537.36")

MAX_REQ = 30000
WORKERS = 8

ASSET_EXT = set("""
png jpg jpeg gif webp svg ico bmp avif cur tga dds ktx ktx2 basis hdr
mp3 ogg oga wav m4a aac flac opus mp4 webm ogv m4v
wasm woff woff2 ttf otf eot
js mjs css json xml txt html htm webmanifest
atlas fnt tmx tsx tsj glb gltf bin dat data pck mem unityweb gz br obj mtl csv ase lua
zip rpa rpyc pak tar
""".split())
TEXT_EXT = {".html", ".htm", ".css", ".js", ".mjs", ".json", ".xml", ".svg", ".txt",
            ".webmanifest", ".atlas", ".fnt", ".tmx", ".tsx", ".tsj", ".csv", ".gltf"}
REWRITE_EXT = {".html", ".htm", ".css", ".js", ".mjs", ".json", ".xml", ".svg", ".webmanifest", ".txt"}
IMG_EXT = {"png", "jpg", "jpeg", "webp", "gif", "avif", "svg"}
BLOCK = ("google-analytics.com", "googletagmanager.com", "doubleclick.net", "facebook.net",
         "connect.facebook", "googlesyndication.com", "adservice.google", "hotjar.",
         "sentry.io", "cloudflareinsights.com", "clarity.ms", "mc.yandex", "scorecardresearch",
         "adsbygoogle", "recaptcha", "amazon-adsystem", "taboola", "outbrain")

_EXT_ALT = "|".join(sorted(ASSET_EXT, key=len, reverse=True))
LIT_RE = re.compile(
    r"""["'`]((?:https?:)?//[^"'`\s<>\\]+|[A-Za-z0-9_@%~./\-:]+?\.(?:__EXT__)(?:\?[^"'`\s<>\\]*)?)["'`]"""
    .replace("__EXT__", _EXT_ALT))
CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)(.*?)\1\s*\)""", re.I | re.S)
CSS_IMPORT_RE = re.compile(r"""@import\s+(?:url\()?\s*['"]([^'"]+)['"]""", re.I)
LINK_RE = re.compile(r"<link\b[^>]*>", re.I)
META_RE = re.compile(r"<meta\b[^>]*>", re.I)
ATTRS_RE = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")
ATTR_RE = re.compile(
    r"""\b(src|poster|data-src|data-original|srcset|data-srcset|data-href|content)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'<>`=]+))""",
    re.I)
LINK_RELS = ("stylesheet", "icon", "preload", "prefetch", "manifest", "modulepreload", "apple-touch-icon")

_BAD = re.compile(r'[<>:"|?*\x00-\x1f\\]')
_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}

JOBS: dict = {}


class Cancelled(Exception):
    pass


# ----------------------------------------------------------------- utilità
def sanitize(seg: str) -> str:
    """Rende sicuro per il filesystem un segmento di percorso (idempotente)."""
    orig = seg
    seg = _BAD.sub("_", seg).strip(" .") or "_"
    if len(seg) > 120:
        root, ext = os.path.splitext(seg)
        seg = root[:100] + "~" + format(zlib.crc32(orig.encode("utf-8", "ignore")) & 0xFFFFFFFF, "x") + ext[:10]
    if seg.split(".")[0].lower() in _RESERVED:
        seg = "_" + seg
    return seg


def path_to_rel(label: str, path: str, ctype: str = "") -> str:
    path = urllib.parse.unquote(path)
    if path == "" or path.endswith("/"):
        path += "index.html"
    else:
        last = path.rsplit("/", 1)[-1]
        if "." not in last and "html" in ctype:
            path += "/index.html"
    segs = [sanitize(s) for s in path.split("/") if s not in ("", ".", "..")]
    return label + "/" + "/".join(segs)


def netloc_key(url: str) -> str:
    sp = urllib.parse.urlsplit(url)
    host = (sp.hostname or "").lower()
    try:
        port = sp.port
    except ValueError:
        port = None
    if port and not ((sp.scheme == "http" and port == 80) or (sp.scheme == "https" and port == 443)):
        host += f":{port}"
    return host


def iri_to_uri(url: str) -> str:
    sp = urllib.parse.urlsplit(url)
    host = sp.hostname or ""
    try:
        host = host.encode("idna").decode("ascii")
    except Exception:
        pass
    if ":" in host:
        host = f"[{host}]"
    try:
        port = sp.port
    except ValueError:
        port = None
    netloc = host + (f":{port}" if port else "")
    path = urllib.parse.quote(sp.path, safe="/%:@!$&'()*+,;=-._~")
    query = urllib.parse.quote(sp.query, safe="=&%:@!$'()*+,;/?-._~")
    return urllib.parse.urlunsplit((sp.scheme, netloc, path, query, ""))


def http_open(url: str, referer: str | None = None, timeout: int = 30):
    headers = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9,it;q=0.8",
               "Accept-Encoding": "identity"}
    if referer:
        headers["Referer"] = referer
    return urllib.request.urlopen(urllib.request.Request(iri_to_uri(url), headers=headers), timeout=timeout)


def blocked(url: str) -> bool:
    low = url.lower()
    return any(t in low for t in BLOCK)


def _ext_of(url_or_path: str) -> str:
    path = urllib.parse.urlsplit(url_or_path).path
    return os.path.splitext(path)[1].lower().lstrip(".")


def is_text(rel: str, ctype: str) -> bool:
    if os.path.splitext(rel)[1].lower() in TEXT_EXT:
        return True
    return ctype.startswith("text/") or "json" in ctype or "javascript" in ctype or "xml" in ctype


def _accept(u: str) -> bool:
    if not u or len(u) > 1500:
        return False
    if u[:12].lower().startswith(("data:", "blob:", "javascript:", "mailto:", "about:", "tel:", "#")):
        return False
    return not any(t in u for t in ("{{", "${", "<%", "{%"))


def _attrs(tag: str) -> dict:
    out = {}
    for m in ATTRS_RE.finditer(tag):
        val = next((g for g in m.groups()[1:] if g is not None), "")
        out[m.group(1).lower()] = htmllib.unescape(val)
    return out


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


# ----------------------------------------------------------------- job
class Job:
    def __init__(self, url: str, shelf=None):
        self.id = secrets.token_hex(6)
        self.shelf = shelf
        self.orig_url = url
        self.itch_title = None
        self.itch_cover_rel = None
        self.url = url
        self.state = "running"      # running | done | error | cancelled
        self.phase = "Avvio"
        self.logs: list = []
        self.nfiles = 0
        self.bytes = 0
        self.nreq = 0
        self.nfail = 0
        self.error = None
        self.game = None
        self.needs_cover = False
        self.stop = False
        self.lock = threading.RLock()
        self.acked = False
        self.finished_at = 0.0
        self.title = None
        self.early_cover = None
        self._entry_html = None
        self.npending = 0
        self.ndone = 0
        self.n_inflight = 0
        self.inflight_total = 0
        self.inflight_read = 0

        self.gid = ""
        self.root: Path = config.GAMES_DIR
        self.files_dir: Path = config.GAMES_DIR
        self.labels: dict = {}      # netloc -> cartella
        self.files: dict = {}       # rel -> url finale
        self.url_rel: dict = {}     # url -> rel
        self.ctypes: dict = {}      # rel -> content-type
        self.meta: dict = {}        # rel -> {ce, ct}
        self.html_urls: list = []
        self.seen: set = set()
        self.entry_url = None
        self.entry_rel = None

    # --- stato
    def log(self, msg: str) -> None:
        with self.lock:
            self.logs.append(msg)
            del self.logs[:-200]
        print("[download] " + msg, flush=True)

    def to_dict(self) -> dict:
        try:
            if self.entry_rel and self._entry_html is None:
                self._entry_html = self._read_rel(self.entry_rel)
            if self._entry_html is not None and self.title is None:
                self.title = self._title(self._entry_html)
            if self._entry_html is not None and not self.early_cover and self.state == "running":
                self.early_cover = self._find_cover(self._entry_html)
        except Exception:  # noqa: BLE001
            pass
        with self.lock:
            remaining = max(0, self.inflight_total - self.inflight_read)
            queued = max(0, self.npending - self.n_inflight)
            avg = self.bytes / max(1, self.nfiles)
            est = self.bytes + remaining + queued * avg
            if self.state == "done":
                est, progress = self.bytes, 1.0
            elif self.phase in ("Avvio", "Scarico la pagina"):
                est, progress = 0, 0.0
            else:
                progress = min(0.99, self.bytes / est) if est > 0 else 0.0
            host = urllib.parse.urlsplit(self.url).hostname or ""
            return {
                "id": self.id, "state": self.state, "phase": self.phase, "url": self.url,
                "files": self.nfiles, "bytes": self.bytes, "est_total": int(est), "progress": progress,
                "failed": self.nfail, "logs": self.logs[-8:], "error": self.error,
                "game_id": self.game["id"] if self.game else None,
                "name": self.game["name"] if self.game else (self.title or host),
                "needs_cover": self.needs_cover, "has_cover": bool(self.early_cover),
                "shelf": self.shelf,
            }

    def cancel(self) -> None:
        self.stop = True

    def _check(self) -> None:
        if self.stop:
            raise Cancelled()

    def start(self) -> None:
        JOBS[self.id] = self
        threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        try:
            self._run()
            self.state = "done"
            self.phase = "Fatto"
            self.log("COMPLETATO: %d file, %.1f MB, %d non scaricati"
                     % (self.nfiles, self.bytes / 1048576, self.nfail))
        except Cancelled:
            self.state = "cancelled"
            self.phase = "Interrotto"
            self.log("Interrotto dall'utente")
            self._cleanup()
        except Exception as e:  # noqa: BLE001
            self.state = "error"
            self.error = str(e) or e.__class__.__name__
            self.log("ERRORE: " + self.error)
            self._cleanup()
        self.finished_at = time.time()

    def _cleanup(self) -> None:
        if self.gid:
            shutil.rmtree(self.root, ignore_errors=True)

    # --- flusso principale
    def _run(self) -> None:
        config.ensure_dirs()
        host = urllib.parse.urlsplit(self.url).hostname or "game"
        self.gid = self._new_id(host)
        self.root = config.GAMES_DIR / self.gid
        self.files_dir = self.root / "files"
        self.files_dir.mkdir(parents=True)
        self._itch_prepare()

        self.phase = "Scarico la pagina"
        if self._try_browser():
            initial = self._scan_all()
        else:
            initial = self.fetch(self.url, entry=True)
        if not self.entry_url:
            raise RuntimeError("Impossibile scaricare la pagina: controlla l'URL e la connessione.")

        self.phase = "Scarico gli asset"
        self.crawl(list(initial) + self._hints())
        self._check()
        self.phase = "Preparo il gioco"
        self._finalize()

    ITCH_IFRAME_RE = re.compile(r"https?://[\w.-]*itch\.zone/html/\d+/[^\"'\s<>\\]*")

    def _is_itch(self) -> bool:
        host = (urllib.parse.urlsplit(self.url).hostname or "").lower()
        return host == "itch.io" or host.endswith(".itch.io")

    def _itch_prepare(self) -> None:
        """Pagina di un gioco su itch.io: scarica solo il gioco (il riquadro incorporato),
        non il resto della pagina (banner, podcast, immagini di altri giochi...)."""
        if not self._is_itch():
            return
        try:
            with http_open(self.url) as r:
                text = _decode(r.read(3 * 1024 * 1024))
        except Exception:  # noqa: BLE001
            return
        flat = htmllib.unescape(htmllib.unescape(text)).replace("\\/", "/")
        m = self.ITCH_IFRAME_RE.search(flat)
        if not m:
            self.log("itch.io: non trovo il riquadro del gioco, scarico la pagina intera")
            return
        title_m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
        if title_m:
            t = re.sub(r"\s+", " ", htmllib.unescape(title_m.group(1))).strip()
            t = re.sub(r"\s*[-|]\s*itch\.io\s*$", "", t, flags=re.I)
            t = re.sub(r"\s+by\s+.+$", "", t)
            self.itch_title = t[:60] or None
        for tag in META_RE.finditer(text):
            a = _attrs(tag.group(0))
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:image", "twitter:image") and a.get("content"):
                self._itch_cover(urllib.parse.urljoin(self.url, a["content"]))
                break
        self.title = self.itch_title
        self.url = m.group(0)
        self.log("itch.io: scarico solo il gioco (" + self.url + ")")

    def _itch_cover(self, url: str) -> None:
        try:
            with http_open(url) as r:
                data = r.read(8 * 1024 * 1024)
        except Exception:  # noqa: BLE001
            return
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            ext = ".png"
        elif data[:3] == b"\xff\xd8\xff":
            ext = ".jpg"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ext = ".webp"
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            ext = ".gif"
        else:
            return
        rel = "__itch/cover" + ext
        path = self.files_dir / "__itch" / ("cover" + ext)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.itch_cover_rel = rel
        self.early_cover = rel

    def _hints(self) -> list:
        """File tipici di alcuni motori web, da provare anche se la pagina non li cita in chiaro."""
        text = self._read_rel(self.entry_rel).lower() if self.entry_rel else ""
        names: list = []
        if "renpy" in text or "ren'py" in text:
            names += ["renpy-pre.js", "renpy.js", "renpy.wasm", "renpy.data", "game.zip", "web-presplash.jpg",
                      "web-presplash.png", "web-presplash.webp", "web-icon.png", "service-worker.js"]
        if "godot" in text:
            names += ["index.js", "index.wasm", "index.pck", "index.audio.worklet.js", "index.png", "index.icon.png"]
        if names:
            self.log("Motore riconosciuto: provo anche i file tipici")
        return [urllib.parse.urljoin(self.entry_url, n) for n in names]

    def _new_id(self, host: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", host.lower()).strip("-")
        if slug.startswith("www-"):
            slug = slug[4:]
        slug = slug[:30].strip("-") or "game"
        while True:
            gid = f"{slug}-{secrets.token_hex(2)}"
            if not (config.GAMES_DIR / gid).exists():
                return gid

    # --- etichette / percorsi
    def label(self, url: str) -> str:
        key = netloc_key(url)
        with self.lock:
            if key not in self.labels:
                lab = sanitize(key.replace(":", "_")) or "host"
                used = set(self.labels.values())
                base, n = lab, 2
                while lab in used:
                    lab = f"{base}_{n}"
                    n += 1
                self.labels[key] = lab
            return self.labels[key]

    def _rel_for(self, url: str, ctype: str) -> str:
        sp = urllib.parse.urlsplit(url)
        return path_to_rel(self.label(url), sp.path, ctype)

    def _write(self, rel: str, chunks, track: bool = False) -> int:
        path = self.files_dir / rel.replace("/", os.sep)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + "." + secrets.token_hex(3) + ".part")
        n = 0
        try:
            with open(tmp, "wb") as f:
                for c in chunks:
                    self._check()
                    f.write(c)
                    n += len(c)
                    with self.lock:
                        self.bytes += len(c)
                        if track:
                            self.inflight_read += len(c)
            os.replace(tmp, path)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        finally:
            if track:
                with self.lock:
                    self.inflight_read -= n
        return n

    def _record(self, rel, url, final, ctype, ce, n, entry=False) -> None:
        with self.lock:
            self.files[rel] = final
            self.url_rel[final] = rel
            self.url_rel[url] = rel
            self.ctypes[rel] = ctype
            self.seen.add(final)
            self.seen.add(url)
            self.nfiles += 1
            if ce:
                self.meta[rel] = {"ce": ce, "ct": ctype}
            if "html" in ctype:
                self.html_urls.append(final)
            if entry:
                self.entry_url = final
                self.entry_rel = rel

    # --- download (modalità base)
    def fetch(self, url: str, entry: bool = False) -> list:
        self._check()
        with self.lock:
            self.nreq += 1
            if self.nreq > MAX_REQ:
                return []
        resp, err = None, None
        for attempt in range(2):
            try:
                resp = http_open(url, referer=self.entry_url or url)
                break
            except urllib.error.HTTPError as e:
                err = f"HTTP {e.code}"
                if e.code in (408, 429, 500, 502, 503, 504) and attempt == 0:
                    time.sleep(1.0)
                    continue
                break
            except Exception as e:  # noqa: BLE001
                err = str(e) or e.__class__.__name__
                if attempt == 0:
                    time.sleep(0.6)
                    continue
        if resp is None:
            if entry:
                raise RuntimeError(f"Impossibile scaricare la pagina ({err})")
            with self.lock:
                self.nfail += 1
            self.log(f"NON SCARICATO ({err}): {url}")
            return []
        try:
            final = resp.geturl()
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            ce = (resp.headers.get("Content-Encoding") or "").strip().lower()
            if entry and "html" not in ctype and _ext_of(final) not in ("html", "htm"):
                raise RuntimeError("L'URL non punta a una pagina web (tipo: %s)" % (ctype or "sconosciuto"))
            rel = self._rel_for(final, ctype)
            try:
                cl = int(resp.headers.get("Content-Length") or 0)
            except ValueError:
                cl = 0
            with self.lock:
                self.n_inflight += 1
                self.inflight_total += cl
            try:
                n = self._write(rel, iter(lambda: resp.read(65536), b""), track=True)
            except OSError as e:
                self.log(f"saltato {rel}: {e}")
                return []
            finally:
                with self.lock:
                    self.n_inflight -= 1
                    self.inflight_total -= cl
        finally:
            resp.close()
        self._record(rel, url, final, ctype, ce, n, entry)
        self.log(rel)
        if ce or not is_text(rel, ctype):
            return []
        return list(self._scan_rel(rel, final))

    # --- browser headless (opzionale)
    def _try_browser(self) -> bool:
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except Exception:
            self.log("Playwright non installato: uso la modalità base")
            return False
        final = None
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
                try:
                    ctx = browser.new_context(user_agent=UA, viewport={"width": 1280, "height": 720},
                                              service_workers="block")
                    page = ctx.new_page()
                    page.on("response", self._on_response)
                    try:
                        page.goto(self.url, wait_until="load", timeout=60000)
                    except Exception:  # noqa: BLE001
                        self.log("Caricamento lento: continuo comunque")
                    page.wait_for_timeout(5000)
                    try:
                        page.mouse.click(640, 360)
                        page.keyboard.press("Enter")
                        page.keyboard.press("Space")
                    except Exception:  # noqa: BLE001
                        pass
                    page.wait_for_timeout(5000)
                    final = page.url
                finally:
                    browser.close()
        except Exception as e:  # noqa: BLE001
            self.log("Browser headless non disponibile (%s): uso la modalità base" % str(e).splitlines()[0][:80])
            return False
        self._check()
        if not self.files or not final:
            return False
        if final not in self.url_rel:
            try:
                self.fetch(final, entry=True)
            except RuntimeError:
                return False
        else:
            with self.lock:
                self.entry_url = final
                self.entry_rel = self.url_rel[final]
        return self.entry_url is not None

    def _on_response(self, resp) -> None:
        try:
            if self.stop:
                return
            if resp.request.method != "GET" or resp.status != 200:
                return
            url = resp.url
            if not url.startswith(("http://", "https://")) or blocked(url):
                return
            ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
            body = resp.body()
            rel = self._rel_for(url, ctype)
            n = self._write(rel, [body])
            self._record(rel, url, url, ctype, "", n)
            self.log(rel)
        except Exception:  # noqa: BLE001
            pass

    def _scan_all(self) -> list:
        out: list = []
        for rel, url in list(self.files.items()):
            if rel in self.meta or not is_text(rel, self.ctypes.get(rel, "")):
                continue
            out += list(self._scan_rel(rel, url))
        return out

    # --- scansione dei riferimenti
    def _scan_rel(self, rel: str, url: str) -> set:
        path = self.files_dir / rel.replace("/", os.sep)
        try:
            if path.stat().st_size > 25 * 1024 * 1024:
                return set()
            text = _decode(path.read_bytes())
        except OSError:
            return set()
        ctype = self.ctypes.get(rel, "")
        ext = os.path.splitext(rel)[1].lower()
        if "html" in ctype or ext in (".html", ".htm"):
            kind = "html"
        elif ext == ".css" or ctype == "text/css":
            kind = "css"
        else:
            kind = "other"
        return self.scan_text(text, url, kind)

    def _bases(self, base: str) -> list:
        out = [base]
        for h in self.html_urls[:3]:
            if h not in out:
                out.append(h)
        return out

    def scan_text(self, text: str, base: str, kind: str) -> set:
        out: set = set()

        def add(u: str, bases=None) -> None:
            u = (u or "").strip()
            if not _accept(u):
                return
            for b in (bases or (base,)):
                try:
                    full = urllib.parse.urljoin(b, u)
                except ValueError:
                    continue
                sp = urllib.parse.urlsplit(full)
                if sp.scheme in ("http", "https") and sp.netloc and not blocked(full):
                    out.add(urllib.parse.urldefrag(full)[0])

        if kind == "html":
            for m in LINK_RE.finditer(text):
                a = _attrs(m.group(0))
                rel = a.get("rel", "").lower()
                if a.get("href") and any(k in rel for k in LINK_RELS):
                    add(a["href"])
            for m in ATTR_RE.finditer(text):
                name = m.group(1).lower()
                val = htmllib.unescape(next((g for g in m.groups()[1:] if g is not None), ""))
                if name in ("srcset", "data-srcset"):
                    for part in val.split(","):
                        tok = part.strip().split(" ")[0]
                        if tok:
                            add(tok)
                elif name == "content":
                    if _ext_of(val) in IMG_EXT and ("/" in val):
                        add(val)
                else:
                    add(val)
        if kind in ("html", "css"):
            for m in CSS_URL_RE.finditer(text):
                add(m.group(2))
            for m in CSS_IMPORT_RE.finditer(text):
                add(m.group(1))
        if kind in ("html", "other"):
            text = text.replace("\\/", "/")   # JSON con slash escapati (http:\/\/...)
            bases = [base] if kind == "html" else self._bases(base)
            for m in LIT_RE.finditer(text):
                lit = htmllib.unescape(m.group(1)) if kind == "html" else m.group(1)
                if _ext_of(lit) not in ASSET_EXT:
                    continue
                if lit.startswith(("http://", "https://", "//")):
                    add(lit, (base,))
                else:
                    add(lit, bases)
        return out

    # --- crawl parallelo
    def crawl(self, initial) -> None:
        ex = ThreadPoolExecutor(max_workers=WORKERS)
        pending: dict = {}

        def submit(u: str) -> None:
            u = urllib.parse.urldefrag(u)[0]
            with self.lock:
                if u in self.seen:
                    return
                self.seen.add(u)
            if blocked(u):
                return
            pending[ex.submit(self.fetch, u)] = u

        try:
            for u in initial:
                submit(u)
            self.npending = len(pending)
            while pending:
                self._check()
                done, _ = wait(list(pending), timeout=0.5, return_when=FIRST_COMPLETED)
                for f in done:
                    pending.pop(f, None)
                    self.ndone += 1
                    try:
                        new = f.result()
                    except Cancelled:
                        raise
                    except Exception:  # noqa: BLE001
                        new = []
                    for u in new:
                        submit(u)
                self.npending = len(pending)
        finally:
            try:
                ex.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                ex.shutdown(wait=False)

    # --- chiusura: titolo, copertina, riscrittura, libreria
    def _read_rel(self, rel: str) -> str:
        try:
            return _decode((self.files_dir / rel.replace("/", os.sep)).read_bytes())
        except OSError:
            return ""

    def _title(self, html_text: str) -> str:
        m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.I | re.S)
        t = htmllib.unescape(m.group(1)) if m else ""
        t = re.sub(r"\s+", " ", t).strip()
        if not t:
            t = (urllib.parse.urlsplit(self.entry_url).hostname or "Gioco").replace("www.", "")
        return t[:60]

    def _find_cover(self, html_text: str):
        def to_rel(u: str):
            try:
                full = urllib.parse.urldefrag(urllib.parse.urljoin(self.entry_url, htmllib.unescape(u.strip())))[0]
            except ValueError:
                return None
            rel = self.url_rel.get(full)
            if rel is None:
                cand = self._rel_for(full, "image/png")
                if (self.files_dir / cand.replace("/", os.sep)).is_file():
                    rel = cand
            if rel and _ext_of(rel) in IMG_EXT and (self.files_dir / rel.replace("/", os.sep)).is_file():
                return rel
            return None

        for m in META_RE.finditer(html_text):
            a = _attrs(m.group(0))
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:image", "og:image:url", "twitter:image", "twitter:image:src") and a.get("content"):
                rel = to_rel(a["content"])
                if rel:
                    return rel
        for m in LINK_RE.finditer(html_text):
            a = _attrs(m.group(0))
            if "apple-touch-icon" in a.get("rel", "").lower() and a.get("href"):
                rel = to_rel(a["href"])
                if rel:
                    return rel

        best, best_key = None, (0, 0)
        words = (("cover", 100), ("thumbnail", 90), ("thumb", 90), ("poster", 80), ("splash", 60),
                 ("banner", 50), ("logo", 40), ("icon", 30))
        for rel in list(self.files):
            if _ext_of(rel) not in IMG_EXT:
                continue
            name = os.path.basename(rel).lower()
            score = max((s for w, s in words if w in name), default=0)
            if not score:
                continue
            try:
                size = (self.files_dir / rel.replace("/", os.sep)).stat().st_size
            except OSError:
                continue
            if size < 4096:
                continue
            if (score, size) > best_key:
                best, best_key = rel, (score, size)
        return best

    def _rewrite(self, main_key: str) -> None:
        pats = []
        for key, label in self.labels.items():
            base = r"(?:https?:)?(?:\\?/){2}" + re.escape(key) + r"(?![\w.\-:])"
            if key == main_key:
                pats.append((re.compile(base + r"(?=\\?/)"), ""))
                pats.append((re.compile(base), "/"))
            else:
                pats.append((re.compile(base), "/__h/" + label))
        integrity = re.compile(r"""\sintegrity\s*=\s*(?:"[^"]*"|'[^']*')""", re.I)
        csp = re.compile(r"""<meta[^>]+http-equiv\s*=\s*["']?content-security-policy["']?[^>]*>""", re.I)
        for dirpath, _dirs, names in os.walk(self.files_dir):
            for name in names:
                path = Path(dirpath) / name
                ext = path.suffix.lower()
                if ext not in REWRITE_EXT:
                    continue
                rel = path.relative_to(self.files_dir).as_posix()
                if rel in self.meta:
                    continue
                try:
                    if path.stat().st_size > 40 * 1024 * 1024:
                        continue
                    text = path.read_bytes().decode("utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                new = text
                for pat, rep in pats:
                    new = pat.sub(lambda _m, r=rep: r, new)
                if ext in (".html", ".htm"):
                    new = integrity.sub("", new)
                    new = csp.sub("", new)
                if new != text:
                    path.write_bytes(new.encode("utf-8"))
            self._check()

    def _finalize(self) -> None:
        entry_html = self._read_rel(self.entry_rel)
        name = self.itch_title or self._title(entry_html)
        cover_rel = self.itch_cover_rel or self._find_cover(entry_html)
        cover_name = None
        if cover_rel:
            src = self.files_dir / cover_rel.replace("/", os.sep)
            cover_name = "cover." + (_ext_of(cover_rel) or "png")
            shutil.copyfile(src, self.root / cover_name)

        self.log("Sistemo i collegamenti per l'uso offline")
        main_key = netloc_key(self.entry_url)
        self._rewrite(main_key)

        segs = self.entry_rel.split("/")[1:]
        entry_path = "/" + "/".join(segs)
        if entry_path.endswith("/index.html"):
            entry_path = entry_path[: -len("index.html")]

        (self.root / "headers.json").write_text(json.dumps(self.meta), encoding="utf-8")
        total = 0
        for dirpath, _d, names in os.walk(self.files_dir):
            for n in names:
                try:
                    total += (Path(dirpath) / n).stat().st_size
                except OSError:
                    pass
        rec = {
            "id": self.gid, "name": name, "url": self.orig_url,
            "main": self.label(self.entry_url), "entry": entry_path,
            "added": int(time.time()), "cover": cover_name, "size": total,
        }
        library.add(rec, self.shelf)
        with self.lock:
            self.game = rec
            self.needs_cover = cover_name is None


def start_job(url: str, shelf=None) -> Job:
    job = Job(url, shelf)
    job.start()
    return job
