#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
localize.py — Convierte el rastreo en bruto de wget en una copia navegable 100% offline.

Por qué hace falta este paso (verificado en coolstar.org):
  1. El sitio mezcla https://coolstar.org/... y https://www.coolstar.org/...  -> se
     unifican en un único árbol para que los enlaces no salgan a Internet.
  2. Hay rutas absolutas de raíz dentro de <style> en línea, p.ej.
     background-image: url('/images/wallpaper-chromebook.jpg').
     Ni wget ni HTTrack reescriben el CSS en línea: sin este paso el fondo se rompe
     al abrir la copia con file:// (y el recurso ni siquiera se descarga).
  3. Los CDN (cdnjs, code.jquery.com) y Google Fonts (fonts.googleapis.com ->
     fonts.gstatic.com) son externos: sin ellos no hay estilos ni iconos.
  4. Cloudflare (Rocket Loader / email-protection) puede romper los scripts y los
     enlaces de correo en local: se neutraliza.
  5. Los enlaces ...windows-install.html?device=XXXX se conservan con su query
     string, que es lo que lee el JS de la guía de instalación.

Uso:
  python3 localize.py --raw raw --out site [--config config.json] [--offline]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import posixpath
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HTML_EXT = {".html", ".htm", ".shtml", ".xhtml"}
CSS_EXT = {".css"}
JS_EXT = {".js", ".mjs"}
TEXT_EXT = HTML_EXT | CSS_EXT | JS_EXT | {".json", ".svg", ".xml", ".webmanifest"}

ASSET_EXT = {
    ".css", ".js", ".mjs", ".json", ".map",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico", ".bmp", ".tif", ".tiff",
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp3", ".ogg", ".wav", ".mp4", ".webm", ".mov",
    ".pdf", ".zip", ".gz", ".bz2", ".xz", ".7z", ".rar", ".tar",
    ".exe", ".msi", ".ipa", ".deb", ".dmg", ".pkg", ".sh", ".txt", ".xml",
}

ILLEGAL = re.compile(r'[<>:"|?*\x00-\x1f]')

RE_STYLE_BLOCK = re.compile(r"(<style\b[^>]*>)(.*?)(</style\s*>)", re.I | re.S)
RE_SCRIPT_BLOCK = re.compile(r"(<script\b[^>]*>)(.*?)(</script\s*>)", re.I | re.S)
RE_TAG = re.compile(r"""<[a-zA-Z](?:[^>"']|"[^"]*"|'[^']*')*>""")
RE_ATTR = re.compile(
    r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)(\s*=\s*)("[^"]*"|'[^']*'|[^\s>]+)"""
)
RE_CSS_URL = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", re.I)
RE_CSS_IMPORT = re.compile(r"""@import\s+(['"])([^'"]+)\1""", re.I)
RE_JS_STRING = re.compile(r"""(?<![\w$])('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")""")

ATTR_KIND = {
    "href": "link", "src": "asset", "poster": "asset", "background": "asset",
    "data-src": "asset", "data-original": "asset", "data-bg": "asset",
    "xlink:href": "asset", "srcset": "srcset", "data-srcset": "srcset",
    "imagesrcset": "srcset", "action": "form", "data": "asset",
}
RE_TAGNAME = re.compile(r"<([a-zA-Z0-9:-]+)")

CF_EMAIL_HEX = re.compile(r"/cdn-cgi/l/email-protection#([0-9a-fA-F]+)")
CF_DATA_EMAIL = re.compile(r'data-cfemail="([0-9a-fA-F]+)"')
CF_ROCKET_TAG = re.compile(
    r"<script[^>]+(?:rocket-loader|/cdn-cgi/scripts/)[^>]*>\s*</script\s*>", re.I
)
CF_EMAIL_JS = re.compile(r"<script[^>]+email-decode[^>]*>\s*</script\s*>", re.I)


def cf_decode(hexstr: str) -> str:
    """Descifra el email ofuscado de Cloudflare (XOR con el primer byte)."""
    try:
        data = bytes.fromhex(hexstr)
        key = data[0]
        return "".join(chr(b ^ key) for b in data[1:])
    except Exception:
        return ""


def sanitize(name: str) -> str:
    """Nombre de fichero válido también en Windows (wget puede guardar '?' y ':')."""
    return ILLEGAL.sub("_", name)


def looks_like_asset(path: str) -> bool:
    ext = posixpath.splitext(path)[1].lower()
    return ext in ASSET_EXT


def sniff_ext(data: bytes) -> str:
    """Deduce la extensión cuando la URL no la trae (p.ej. /css?family=Ubuntu)."""
    head = data[:2048].lstrip().lower()
    if head.startswith(b"<!doctype html") or b"<html" in head or b"<head" in head:
        return ".html"
    if head.startswith(b"<?xml") or head.startswith(b"<svg"):
        return ".svg"
    if (b"@font-face" in head or b"@import" in head or b"@media" in head
            or re.search(rb"[.#a-z][^\n{}]{0,80}\{[^}]{0,200}\}", head)):
        return ".css"
    if head.startswith(b"/*") or b"function(" in head or b"function (" in head or head.startswith(b"var "):
        return ".js"
    if data[:4] == b"wOF2":
        return ".woff2"
    if data[:4] == b"wOFF":
        return ".woff"
    if data[:8].startswith(b"\x89PNG"):
        return ".png"
    return ".bin"


def q(path: str) -> str:
    """Ruta relativa segura para el navegador (espacios -> %20, sin doble-encodear)."""
    return urllib.parse.quote(path, safe="/%:@&=+$,~!()'")


class RobotsCache:
    """Comprueba robots.txt una vez por host. La usan el rastreador y el localizador."""

    def __init__(self, ua: str, fetch, enabled: bool = True):
        self.ua, self.fetch, self.enabled = ua, fetch, enabled
        self._cache: dict[str, object] = {}

    def allowed(self, url: str) -> bool:
        if not self.enabled:
            return True
        u = urllib.parse.urlsplit(url)
        host = u.netloc.lower()
        if host not in self._cache:
            parser = None
            got = self.fetch(f"{u.scheme}://{host}/robots.txt")
            if got:
                from urllib.robotparser import RobotFileParser  # noqa: PLC0415
                parser = RobotFileParser()
                try:
                    parser.parse(got[0].decode("utf-8", "replace").splitlines())
                except Exception:
                    parser = None
            self._cache[host] = parser
        parser = self._cache[host]
        if parser is None:
            return True
        try:
            return bool(parser.can_fetch(self.ua, url))
        except Exception:
            return True


class Localizer:
    def __init__(self, cfg: dict, raw: Path, out: Path, offline: bool = False,
                 verbose: bool = True, ignore_robots: bool = False):
        self.cfg = cfg
        self.raw = Path(raw)
        self.out = Path(out)
        self.offline = offline
        self.verbose = verbose
        self.canonical = cfg["canonical_host"]
        self.primary = set(cfg["primary_hosts"])
        self.subs = set(cfg.get("site_subdomains", []))
        self.asset_hosts = set(cfg.get("asset_hosts", []))
        self.asset_only = set(cfg.get("asset_only_hosts", []))
        self.reject = [re.compile(p, re.I) for p in cfg.get("reject_regex", [])]
        self.tracking = [re.compile(p, re.I) for p in cfg.get("tracking_url_patterns", [])]
        self.strip_tracking = cfg.get("strip_tracking", True)
        self.delay = float(cfg.get("rate", {}).get("asset_delay_seconds", 0.4))
        self.timeout = float(cfg.get("rate", {}).get("timeout_seconds", 30))
        self.tries = int(cfg.get("rate", {}).get("tries", 3))
        self.max_bytes = int(cfg.get("max_asset_bytes", 262144000))
        self.ua = cfg.get("user_agent", "Mozilla/5.0")

        # (host, path, query) -> ruta local de salida
        self.index: dict[tuple[str, str, str], Path] = {}
        # ruta local de salida -> (host, path) de origen, para resolver relativos
        self.origin: dict[Path, tuple[str, str]] = {}
        self.robots = RobotsCache(self.ua, lambda u: self.fetch(u), enabled=not ignore_robots)
        self.downloaded: list[str] = []
        self.excluded_links: list[str] = []
        self.skipped_robots: list[str] = []
        self.failed: list[tuple[str, str]] = []
        self.external: dict[str, int] = {}
        self.auto_hosts: set[str] = set()
        self.rewritten = 0
        self.files_changed = 0
        self.cf_fixes = 0
        self.tracking_removed = 0
        self._last_fetch = 0.0

    # ------------------------------------------------------------------ índice
    def _out_path(self, host: str, relpath: str) -> Path:
        relpath = relpath.lstrip("/")
        parts = [sanitize(p) for p in relpath.split("/") if p not in ("", ".")]
        if host in self.primary:
            base = self.out
        elif host in self.subs:
            base = self.out / "_sites" / host
        else:
            base = self.out / "_assets" / host
        return base.joinpath(*parts) if parts else base / "index.html"

    def _register(self, host: str, path: str, query: str, dest: Path):
        path = path or "/"
        self.index[(host, path, query)] = dest
        self.index.setdefault((host, path, ""), dest)
        # variantes por --adjust-extension y por index de directorio
        if path.endswith(".html"):
            self.index.setdefault((host, path[:-5], ""), dest)
        if path.endswith("/index.html"):
            self.index.setdefault((host, path[:-10], ""), dest)
            self.index.setdefault((host, path[:-11], ""), dest)
        elif path.endswith("/"):
            self.index.setdefault((host, path + "index.html", ""), dest)
        for alias in {urllib.parse.unquote(path), urllib.parse.quote(path, safe="/")}:
            if alias != path:
                self.index.setdefault((host, alias, query), dest)
                self.index.setdefault((host, alias, ""), dest)
        self.origin[dest] = (host, path)
        # un mismo fichero puede servirse desde coolstar.org y www.coolstar.org
        if host in self.primary:
            for h in self.primary:
                self.index.setdefault((h, path, query), dest)
                self.index.setdefault((h, path, ""), dest)

    def build_index(self):
        """Indexa el árbol en bruto de wget (raw/<host>/<ruta>) y lo copia a out/."""
        if not self.raw.exists():
            raise SystemExit(f"No existe el directorio de rastreo: {self.raw}")
        hosts = sorted(p for p in self.raw.iterdir()
                       if p.is_dir() and "." in p.name and not p.name.startswith("hts-"))
        copied = 0
        for hostdir in hosts:
            host = hostdir.name.lower()
            for f in sorted(hostdir.rglob("*")):
                if not f.is_file():
                    continue
                rel = f.relative_to(hostdir).as_posix()
                if "?" in rel:
                    path, _, query = rel.partition("?")
                elif "%3F" in rel:
                    # wget --restrict-file-names=windows guarda '?' como '%3F'
                    p, _, qq = rel.partition("%3F")
                    path, query = urllib.parse.unquote(p), urllib.parse.unquote(qq)
                else:
                    path, query = rel, ""
                path = "/" + path
                if path.endswith("/"):
                    path += "index.html"
                dest = self._out_path(host, path)
                if query:
                    # ficheros con query (p.ej. css?family=Ubuntu) -> nombre estable
                    stem, ext = posixpath.splitext(path)
                    digest = hashlib.sha1(query.encode()).hexdigest()[:10]
                    ext = ext or sniff_ext(f.read_bytes())
                    dest = self._out_path(host, f"{stem}__q_{digest}{ext}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists() or f.stat().st_mtime > dest.stat().st_mtime:
                    shutil.copy2(f, dest)
                    copied += 1
                self._register(host, path, query, dest)
        self.log(f"Indexado y fusionado: {copied} ficheros nuevos/actualizados en {self.out}")

    # ----------------------------------------------------------------- red
    def _excluded(self, url: str) -> bool:
        return any(r.search(url) for r in self.reject)

    def url_for_fetch(self, url: str) -> str:
        """Punto de extensión (tests / proxy): transforma la URL antes de pedirla."""
        return url

    def fetch(self, url: str) -> tuple[bytes, str] | None:
        if self.offline:
            return None
        wait = self.delay - (time.monotonic() - self._last_fetch)
        if wait > 0:
            time.sleep(wait)
        for attempt in range(1, self.tries + 1):
            try:
                req = urllib.request.Request(self.url_for_fetch(url), headers={
                    "User-Agent": self.ua,
                    "Accept": "*/*",
                    "Accept-Language": "en-US,en;q=0.9",
                })
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    data = r.read(self.max_bytes + 1)
                    ctype = r.headers.get("Content-Type", "").split(";")[0].strip()
                self._last_fetch = time.monotonic()
                if len(data) > self.max_bytes:
                    self.failed.append((url, "supera max_asset_bytes"))
                    return None
                return data, ctype
            except urllib.error.HTTPError as exc:
                self._last_fetch = time.monotonic()
                if exc.code in (400, 401, 403, 404, 405, 410, 451):
                    self.failed.append((url, f"HTTP {exc.code}"))
                    return None      # error permanente: no insistir
                if attempt == self.tries:
                    self.failed.append((url, f"HTTP {exc.code}"))
                    return None
                time.sleep(min(5.0, 1.5 * attempt))
            except Exception as exc:  # noqa: BLE001
                self._last_fetch = time.monotonic()
                if attempt == self.tries:
                    self.failed.append((url, str(exc)))
                    return None
                time.sleep(min(5.0, 1.5 * attempt))
        return None

    def _dest_for_download(self, host: str, path: str, query: str, ctype: str) -> Path:
        p = path
        if p.endswith("/") or p == "":
            p += "index.html"
        stem, ext = posixpath.splitext(p)
        if not ext:
            guess = mimetypes.guess_extension(ctype or "") or ""
            if ctype == "text/html":
                guess = ".html"
            elif ctype == "text/css":
                guess = ".css"
            elif ctype in ("application/javascript", "text/javascript"):
                guess = ".js"
            p = p + (guess or ".bin")
            stem, ext = posixpath.splitext(p)
        if query:
            digest = hashlib.sha1(query.encode()).hexdigest()[:10]
            p = f"{stem}__q_{digest}{ext}"
        return self._out_path(host, p)

    def ensure_local(self, host: str, path: str, query: str, kind: str) -> Path | None:
        """Devuelve la ruta local del recurso; si falta y procede, lo descarga."""
        path = path or "/"
        for key in ((host, path, query), (host, path, ""),
                    (host, urllib.parse.unquote(path), query),
                    (host, urllib.parse.unquote(path), "")):
            if key in self.index:
                return self.index[key]
        for variant in (path + ".html", path.rstrip("/") + "/index.html"):
            if (host, variant, "") in self.index:
                return self.index[(host, variant, "")]
        if self.offline:
            return None

        internal = host in self.primary or host in self.subs
        if internal and kind in ("link", "frame", "form"):
            # el rastreo de páginas es cosa de la fase 1 (que respeta robots.txt);
            # aquí sólo se completan recursos, nunca se descubren páginas nuevas
            return None
        if not internal:
            # fuera del sitio sólo se bajan recursos, nunca páginas de navegación
            if kind in ("link", "frame", "form"):
                return None
            allowed = host in self.asset_hosts
            if not allowed and host in self.asset_only:
                allowed = looks_like_asset(path)
            if not allowed and kind == "asset" and looks_like_asset(path):
                allowed = True      # recurso necesario de un host no listado
                self.auto_hosts.add(host)
            if not allowed:
                return None
        url = f"https://{host}{path}" + (f"?{query}" if query else "")
        if self._excluded(url):
            return None
        if not self.robots.allowed(url):
            self.skipped_robots.append(url)
            return None
        got = self.fetch(url)
        if got is None:
            return None
        data, ctype = got
        dest = self._dest_for_download(host, path, query, ctype)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        self._register(host, path, query, dest)
        self.downloaded.append(url)
        self.log(f"  + descargado {url}")
        # los CSS nuevos (p.ej. Google Fonts) traen más recursos dentro
        if dest.suffix.lower() == ".css":
            self.process_file(dest)
        return dest

    # -------------------------------------------------------------- reescritura
    def rel(self, src: Path, dst: Path) -> str:
        return q(posixpath.normpath(os.path.relpath(dst, src.parent).replace(os.sep, "/")))

    def map_ref(self, ref: str, host: str, path: str, src: Path, kind: str) -> str | None:
        ref = ref.strip()
        if not ref or ref.startswith(("#", "data:", "mailto:", "tel:", "javascript:", "about:", "blob:")):
            return None
        # idempotencia: si ya es una ruta relativa que existe en disco, no se toca
        if not ref.startswith(("http://", "https://", "//", "/")):
            probe = urllib.parse.unquote(ref.split("#", 1)[0].split("?", 1)[0])
            if probe and (src.parent / probe).exists():
                return None
        base = f"https://{host}{path}"
        try:
            absu = urllib.parse.urljoin(base, ref)
            u = urllib.parse.urlsplit(absu)
        except ValueError:
            return None
        if u.scheme not in ("http", "https"):
            return None
        thost = u.netloc.lower().split(":")[0]
        tpath = urllib.parse.unquote(u.path) or "/"
        tquery = u.query
        frag = ("#" + u.fragment) if u.fragment else ""

        internal = thost in self.primary or thost in self.subs
        if not internal:
            known = thost in self.asset_hosts or thost in self.asset_only
            if kind in ("link", "frame", "form") and not known:
                self.external[thost] = self.external.get(thost, 0) + 1
                return None
            if kind in ("link", "frame", "form") and known:
                # enlaces de navegación hacia CDN: no son recursos, se dejan
                self.external[thost] = self.external.get(thost, 0) + 1
                return None
        dest = self.ensure_local(thost, tpath, tquery, kind)
        if dest is None:
            if internal and kind in ("asset", "srcset"):
                # recurso del propio sitio que no se pudo bajar: se apunta igualmente
                # a su ruta local (nunca al sitio original) y se anota en el informe
                p = tpath + ("index.html" if tpath.endswith("/") else "")
                dest = self._out_path(thost, p)
                self.failed.append((f"https://{thost}{tpath}", "recurso no descargado"))
            elif internal:
                # página del propio sitio excluida a propósito (robots, login, APT):
                # se apunta al sitio real en vez de dejar una ruta local rota
                live = f"https://{thost}{tpath}" + (f"?{tquery}" if tquery else "") + frag
                self.excluded_links.append(live)
                return live
            else:
                self.external[thost] = self.external.get(thost, 0) + 1
                return None
        out = self.rel(src, dest)
        # las query string se conservan salvo que ya estén codificadas en el nombre
        # (windows-install.html?device=XXXX lo necesita el JS de la guía)
        if tquery and "__q_" not in dest.name:
            out += "?" + tquery
        return out + frag

    def _css(self, text: str, host: str, path: str, src: Path) -> str:
        def sub_url(m):
            new = self.map_ref(m.group(2), host, path, src, "asset")
            if new is None:
                return m.group(0)
            self.rewritten += 1
            return f"url({m.group(1)}{new}{m.group(1)})"

        def sub_imp(m):
            new = self.map_ref(m.group(2), host, path, src, "asset")
            if new is None:
                return m.group(0)
            self.rewritten += 1
            return f"@import {m.group(1)}{new}{m.group(1)}"

        text = RE_CSS_IMPORT.sub(sub_imp, text)
        return RE_CSS_URL.sub(sub_url, text)

    def _js(self, text: str, host: str, path: str, src: Path) -> str:
        def sub(m):
            raw = m.group(1)
            inner = raw[1:-1]
            if not inner or "\\" in inner or "${" in inner:
                return raw
            if not (inner.startswith(("http://", "https://", "//", "/")) or looks_like_asset(inner.split("?")[0])):
                return raw
            new = self.map_ref(inner, host, path, src, "asset")
            if new is None or new == inner:
                return raw
            self.rewritten += 1
            return raw[0] + new + raw[0]
        return RE_JS_STRING.sub(sub, text)

    def _srcset(self, value: str, host: str, path: str, src: Path) -> str:
        out = []
        for cand in value.split(","):
            cand = cand.strip()
            if not cand:
                continue
            bits = cand.split(None, 1)
            new = self.map_ref(bits[0], host, path, src, "asset")
            if new is not None:
                self.rewritten += 1
                bits[0] = new
            out.append(" ".join(bits))
        return ", ".join(out)

    def _cloudflare(self, text: str) -> str:
        before = text
        text = CF_ROCKET_TAG.sub("", text)
        text = CF_EMAIL_JS.sub("", text)
        text = re.sub(r'\sdata-cf-settings="[^"]*"', "", text, flags=re.I)
        text = re.sub(r'type=["\']text/rocketscript["\']', 'type="text/javascript"', text, flags=re.I)
        # sin Rocket Loader, data-rocketsrc debe volver a ser un src normal
        text = re.sub(r'(\s)data-rocketsrc(\s*=)', r'\1src\2', text, flags=re.I)
        text = re.sub(r'(\s)data-rocketlazyloadscript(\s*=)', r'\1src\2', text, flags=re.I)

        def mail(m):
            dec = cf_decode(m.group(1))
            return ("mailto:" + dec) if dec else m.group(0)

        text = CF_EMAIL_HEX.sub(mail, text)

        def span(m):
            dec = cf_decode(m.group(1))
            return ("cfemail=\"" + dec + "\"") if dec else m.group(0)

        text = CF_DATA_EMAIL.sub(lambda m: span(m), text)
        text = re.sub(r'<span[^>]*cfemail="([^"]+)"[^>]*>.*?</span>',
                      lambda m: m.group(1), text, flags=re.S)
        if text != before:
            self.cf_fixes += 1
        return text

    def _html(self, text: str, host: str, path: str, src: Path) -> str:
        text = self._cloudflare(text)

        if self.strip_tracking and self.tracking:
            def drop_script(m):
                if any(p.search(m.group(1)) for p in self.tracking):
                    self.tracking_removed += 1
                    return "<!-- analítica eliminada para uso offline -->"
                return m.group(0)
            text = RE_SCRIPT_BLOCK.sub(drop_script, text)

        blocks: list[tuple[str, str]] = []

        def stash(m, kind):
            inner = m.group(2)
            if not inner.strip():
                return m.group(0)
            token = f"@@CSBLOCK{len(blocks)}@@"
            blocks.append((kind, inner))
            return m.group(1) + token + m.group(3)

        text = RE_SCRIPT_BLOCK.sub(lambda m: stash(m, "js"), text)
        text = RE_STYLE_BLOCK.sub(lambda m: stash(m, "css"), text)

        def do_tag(m):
            tag = m.group(0)
            low = tag.lower()
            tm = RE_TAGNAME.match(tag)
            tagname = tm.group(1).lower() if tm else ""
            if self.strip_tracking and any(p.search(tag) for p in self.tracking):
                self.tracking_removed += 1
                return "<!-- recurso de analítica eliminado para uso offline -->"
            if tagname == "base":
                # un <base> apuntando al sitio original rompería las rutas relativas
                return "<!-- <base> eliminado para uso offline -->"
            if tagname in ("iframe", "frame"):
                kind_default = "frame"
            else:
                kind_default = None

            def do_attr(am):
                name, eq, val = am.group(1), am.group(2), am.group(3)
                lname = name.lower()
                quote_ch = val[0] if val[:1] in ("'", '"') else ""
                inner = val[1:-1] if quote_ch else val
                if lname == "style":
                    new = self._css(inner, host, path, src)
                    return f"{name}{eq}{quote_ch}{new}{quote_ch}" if quote_ch else f"{name}{eq}{new}"
                kind = ATTR_KIND.get(lname, kind_default)
                if kind is None:
                    return am.group(0)
                if lname == "href":
                    # <link rel=stylesheet|icon|preload> SÍ es un recurso, no navegación
                    kind = "link" if tagname in ("a", "area") else "asset"
                elif lname == "src" and tagname in ("iframe", "frame"):
                    kind = "frame"
                if kind == "srcset":
                    new = self._srcset(inner, host, path, src)
                else:
                    mapped = self.map_ref(inner, host, path, src, kind)
                    if mapped is None:
                        return am.group(0)
                    self.rewritten += 1
                    new = mapped
                return f"{name}{eq}{quote_ch}{new}{quote_ch}" if quote_ch else f"{name}{eq}{new}"

            return RE_ATTR.sub(do_attr, tag)

        text = RE_TAG.sub(do_tag, text)

        for i, (kind, inner) in enumerate(blocks):
            new = self._css(inner, host, path, src) if kind == "css" else self._js(inner, host, path, src)
            text = text.replace(f"@@CSBLOCK{i}@@", new)
        return text

    def process_file(self, f: Path):
        ext = f.suffix.lower()
        if ext not in TEXT_EXT:
            return
        host, path = self.origin.get(f, (self.canonical, "/" + f.name))
        data = f.read_bytes()
        try:
            text, enc = data.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            text, enc = data.decode("latin-1"), "latin-1"
        if ext in HTML_EXT or ext in (".svg", ".xml"):
            new = self._html(text, host, path, f)
        elif ext in CSS_EXT:
            new = self._css(text, host, path, f)
        elif ext in JS_EXT:
            new = self._js(text, host, path, f)
        else:
            new = self._js(text, host, path, f) if ext == ".json" else text
        if new != text:
            f.write_bytes(new.encode(enc))
            self.files_changed += 1

    def load_previous_map(self):
        """Reutiliza los recursos ya descargados en pasadas anteriores."""
        mp = self.out.parent / "mapa-recursos.json"
        self._map_path = mp
        self._prev_map: dict[str, str] = {}
        if not mp.is_file():
            return
        try:
            self._prev_map = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            return
        for url, rel in self._prev_map.items():
            dest = self.out / rel
            if not dest.is_file():
                continue
            u = urllib.parse.urlsplit(url)
            self._register(u.netloc.lower(), urllib.parse.unquote(u.path) or "/", u.query, dest)

    def save_map(self):
        merged = dict(getattr(self, "_prev_map", {}))
        for url in self.downloaded:
            u = urllib.parse.urlsplit(url)
            dest = self.index.get((u.netloc.lower(), urllib.parse.unquote(u.path) or "/", u.query))
            if dest:
                merged[url] = dest.relative_to(self.out).as_posix()
        getattr(self, "_map_path", self.out.parent / "mapa-recursos.json").write_text(
            json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")

    def run(self):
        self.out.mkdir(parents=True, exist_ok=True)
        self.load_previous_map()
        self.build_index()
        files = [p for p in sorted(self.out.rglob("*"))
                 if p.is_file() and p.suffix.lower() in TEXT_EXT]
        total = len(files)
        for n, f in enumerate(files, 1):
            self.process_file(f)
            if self.verbose and n % 25 == 0:
                self.log(f"  reescritos {n}/{total} ficheros de texto…")
        self.log(f"Reescritura: {self.rewritten} referencias en {self.files_changed} ficheros")
        self.save_map()
        return self.report()

    def log(self, msg: str):
        if self.verbose:
            print(msg, flush=True)

    def report(self) -> dict:
        return {
            "referencias_reescritas": self.rewritten,
            "ficheros_modificados": self.files_changed,
            "recursos_descargados_extra": len(self.downloaded),
            "descargas_extra": self.downloaded,
            "enlaces_excluidos_que_apuntan_al_sitio_real": sorted(set(self.excluded_links)),
            "omitidos_por_robots": sorted(set(self.skipped_robots)),
            "fallos": self.failed,
            "hosts_externos_restantes": dict(sorted(self.external.items(), key=lambda kv: -kv[1])),
            "hosts_anadidos_automaticamente": sorted(self.auto_hosts),
            "cloudflare_corregido_en": self.cf_fixes,
            "scripts_analitica_eliminados": self.tracking_removed,
        }


def load_config(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Convierte un rastreo de wget en copia offline.")
    here = Path(__file__).resolve().parent
    ap.add_argument("--raw", required=True, type=Path, help="directorio raw/<host>/… de wget")
    ap.add_argument("--out", required=True, type=Path, help="directorio de la copia final")
    ap.add_argument("--config", type=Path, default=here / "config.json")
    ap.add_argument("--report", type=Path, default=None)
    ap.add_argument("--offline", action="store_true", help="no descargar nada; sólo reescribir")
    ap.add_argument("--ignore-robots", action="store_true",
                    help="ignora robots.txt al completar recursos (por defecto se respeta)")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    loc = Localizer(cfg, a.raw, a.out, offline=a.offline, verbose=not a.quiet,
                    ignore_robots=a.ignore_robots)
    rep = loc.run()
    report_path = a.report or (a.out.parent / "informe-localizacion.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    if not a.quiet:
        print(f"Informe: {report_path}")
        if rep["hosts_externos_restantes"]:
            print("Referencias externas que quedan (enlaces de navegación, esperado):")
            for h, n in list(rep["hosts_externos_restantes"].items())[:12]:
                print(f"   {h}: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
