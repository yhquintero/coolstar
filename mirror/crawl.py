#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
crawl.py — Rastreador en Python puro: alternativa a wget sin dependencias externas.

Existe porque en Windows instalar wget puede fallar (winget, PATH, permisos).
Con este motor basta tener Python: produce EXACTAMENTE el mismo árbol `raw/<host>/…`
que wget, de modo que localize.py y verify.py funcionan igual.

Ventaja añadida sobre wget: sí analiza el CSS dentro de <style> en línea, así que
descarga los fondos (`/images/wallpaper-*.jpg|webp`) ya en la fase 1.

Uso directo:
  python3 crawl.py --raw raw --seeds seeds.txt [--ignore-robots] [--fast]
"""

from __future__ import annotations

import argparse
import collections
import json
import posixpath
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from localize import (RE_ATTR, RE_CSS_IMPORT, RE_CSS_URL, RE_SCRIPT_BLOCK,
                      RE_STYLE_BLOCK, RE_TAG, RE_TAGNAME, RobotsCache, load_config,
                      sniff_ext)

# caracteres prohibidos en nombres de fichero de Windows -> se codifican %XX
ILLEGAL_WIN = '<>:"|?*\\'
PAGE_EXT = {".html", ".htm", ".shtml", ".xhtml"}


def restrict(name: str) -> str:
    """Equivalente a wget --restrict-file-names=windows."""
    out = []
    for ch in name:
        if ch in ILLEGAL_WIN or ord(ch) < 32:
            out.append("%%%02X" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


class Crawler:
    def __init__(self, cfg: dict, raw: Path, seeds: list[str], log: Path | None = None,
                 ignore_robots: bool = False, fast: bool = False, verbose: bool = True,
                 max_urls: int = 30000):
        self.cfg = cfg
        self.raw = Path(raw)
        self.seeds = list(seeds)
        self.log_path = log
        self.ignore_robots = ignore_robots
        self.verbose = verbose
        self.max_urls = max_urls

        self.hosts = set(cfg["primary_hosts"]) | set(cfg.get("site_subdomains", [])) \
            | set(cfg.get("wget_extra_hosts", []))
        self.reject = [re.compile(p, re.I) for p in cfg.get("reject_regex", [])]
        rate = cfg.get("rate", {})
        self.wait = 0.0 if fast else float(rate.get("wait_seconds", 1.0))
        self.random_wait = (not fast) and bool(rate.get("random_wait", True))
        self.timeout = float(rate.get("timeout_seconds", 30))
        self.tries = int(rate.get("tries", 3))
        self.max_bytes = int(cfg.get("max_asset_bytes", 262144000))
        self.limit_rate = self._parse_rate(rate.get("limit_rate"))
        self.ua = cfg.get("user_agent", "Mozilla/5.0")

        self.seen: set[str] = set()
        self.fetched = 0
        self.reused = 0
        self.bytes = 0
        self.failed: list[tuple[str, str]] = []
        self.skipped_robots: list[str] = []
        self.skipped_filter: list[str] = []
        self._robots: dict[str, object] = {}
        self._last = 0.0
        self._log_fh = open(log, "a", encoding="utf-8") if log else None

    # ------------------------------------------------------------------ utilidades
    @staticmethod
    def _parse_rate(value) -> float:
        if not value:
            return 0.0
        s = str(value).strip().lower()
        mult = 1
        if s.endswith("k"):
            mult, s = 1024, s[:-1]
        elif s.endswith("m"):
            mult, s = 1024 * 1024, s[:-1]
        try:
            return float(s) * mult
        except ValueError:
            return 0.0

    def log(self, msg: str):
        if self._log_fh:
            self._log_fh.write(msg + "\n")
            self._log_fh.flush()
        if self.verbose:
            print(msg, flush=True)

    def url_for_fetch(self, url: str) -> str:
        """Punto de extensión (tests / proxy)."""
        return url

    def allowed(self, url: str) -> bool:
        host = urllib.parse.urlsplit(url).netloc.lower().split(":")[0]
        return host in self.hosts

    def rejected(self, url: str) -> bool:
        return any(r.search(url) for r in self.reject)

    def robots_ok(self, url: str) -> bool:
        if not hasattr(self, "_robots_cache"):
            self._robots_cache = RobotsCache(
                self.ua,
                lambda u: (lambda g: (g[0], g[1]) if g else None)(self.fetch(u, retries=1)),
                enabled=not self.ignore_robots)
        return self._robots_cache.allowed(url)

    # ------------------------------------------------------------------ ficheros
    def candidates(self, url: str, ctype: str | None = None) -> list[Path]:
        """Rutas de destino posibles, con la misma convención que wget."""
        u = urllib.parse.urlsplit(url)
        host = u.netloc.lower().split(":")[0]
        path = urllib.parse.unquote(u.path) or "/"
        if path.endswith("/"):
            path += "index.html"
        parts = [restrict(p) for p in path.split("/") if p not in ("", ".")]
        rel = "/".join(parts) or "index.html"
        base = self.raw / host / rel
        if u.query:
            return [base.with_name(base.name + "%3F" + restrict(urllib.parse.unquote(u.query)))]
        if not posixpath.splitext(rel)[1]:
            # --adjust-extension: /pagina -> pagina.html. Se prueban ambos nombres
            # para que la reanudación encuentre lo ya descargado.
            html_variant = base.with_name(base.name + ".html")
            if ctype and ctype.split(";")[0].strip() == "text/html":
                return [html_variant, base]
            return [base, html_variant]
        return [base]

    def existing(self, url: str) -> Path | None:
        for cand in self.candidates(url):
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
        return None

    # ------------------------------------------------------------------ red
    def _throttle(self):
        if self.wait <= 0:
            return
        delay = self.wait * (random.uniform(0.5, 1.5) if self.random_wait else 1.0)
        gap = time.monotonic() - self._last
        if gap < delay:
            time.sleep(delay - gap)

    def fetch(self, url: str, retries: int | None = None) -> tuple[bytes, str, str] | None:
        tries = self.tries if retries is None else retries
        for attempt in range(1, tries + 1):
            self._throttle()
            try:
                req = urllib.request.Request(self.url_for_fetch(url), headers={
                    "User-Agent": self.ua,
                    "Accept": "*/*",
                    "Accept-Language": "en-US,en;q=0.9",
                })
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    chunks, total, t0 = [], 0, time.monotonic()
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                        if total > self.max_bytes:
                            self._last = time.monotonic()
                            self.failed.append((url, "supera max_asset_bytes"))
                            return None
                        if self.limit_rate:
                            expected = total / self.limit_rate
                            spent = time.monotonic() - t0
                            if expected > spent:
                                time.sleep(expected - spent)
                    data = b"".join(chunks)
                    ctype = r.headers.get("Content-Type", "").split(";")[0].strip()
                    final = r.geturl()
                self._last = time.monotonic()
                self.bytes += total
                # la URL final puede ser local (tests) o del sitio real
                final_real = url if "127.0.0.1" in final or "localhost" in final else final
                return data, ctype, final_real
            except urllib.error.HTTPError as exc:
                self._last = time.monotonic()
                if exc.code in (400, 401, 403, 404, 405, 410, 451) or attempt == tries:
                    self.failed.append((url, f"HTTP {exc.code}"))
                    return None
                time.sleep(min(5.0, 1.5 * attempt))
            except Exception as exc:  # noqa: BLE001
                self._last = time.monotonic()
                if attempt == tries:
                    self.failed.append((url, str(exc)))
                    return None
                time.sleep(min(5.0, 1.5 * attempt))
        return None

    # ------------------------------------------------------------------ parseo
    def links(self, text: str, base: str) -> list[tuple[str, str]]:
        """Devuelve (url_absoluta, tipo) con tipo 'page' o 'asset'."""
        found: list[tuple[str, str]] = []

        def add(ref: str, kind: str):
            ref = (ref or "").strip()
            if not ref or ref.startswith(("#", "data:", "mailto:", "tel:", "javascript:", "about:", "blob:")):
                return
            try:
                absu = urllib.parse.urldefrag(urllib.parse.urljoin(base, ref))[0]
            except ValueError:
                return
            if absu.startswith(("http://", "https://")):
                found.append((absu, kind))

        css_chunks = []
        for m in RE_SCRIPT_BLOCK.finditer(text):
            pass  # el JS no se parsea: de eso se encarga localize.py
        body = RE_SCRIPT_BLOCK.sub(lambda m: m.group(1) + m.group(3), text)
        for m in RE_STYLE_BLOCK.finditer(body):
            css_chunks.append(m.group(2))
        body = RE_STYLE_BLOCK.sub(lambda m: m.group(1) + m.group(3), body)

        for tag in RE_TAG.finditer(body):
            t = tag.group(0)
            tm = RE_TAGNAME.match(t)
            name = tm.group(1).lower() if tm else ""
            for am in RE_ATTR.finditer(t):
                attr = am.group(1).lower()
                val = am.group(3)
                val = val[1:-1] if val[:1] in ("'", '"') else val
                if attr == "style":
                    css_chunks.append(val)
                elif attr in ("href", "src", "poster", "background", "data-src"):
                    if attr == "href":
                        kind = "page" if name in ("a", "area", "iframe", "frame") else "asset"
                    else:
                        kind = "asset"
                    add(val, kind)
                elif attr in ("srcset", "data-srcset", "imagesrcset"):
                    for cand in val.split(","):
                        bits = cand.strip().split(None, 1)
                        if bits:
                            add(bits[0], "asset")
        for css in css_chunks:
            found.extend(self.css_links(css, base))
        return found

    def css_links(self, text: str, base: str) -> list[tuple[str, str]]:
        out = []
        for m in RE_CSS_IMPORT.finditer(text):
            out.append((m.group(2), "asset"))
        for m in RE_CSS_URL.finditer(text):
            out.append((m.group(2), "asset"))
        res = []
        for ref, kind in out:
            ref = ref.strip()
            if not ref or ref.startswith(("data:", "#")):
                continue
            try:
                absu = urllib.parse.urldefrag(urllib.parse.urljoin(base, ref))[0]
            except ValueError:
                continue
            if absu.startswith(("http://", "https://")):
                res.append((absu, kind))
        return res

    # ------------------------------------------------------------------ bucle
    def run(self) -> dict:
        self.raw.mkdir(parents=True, exist_ok=True)
        queue: collections.deque = collections.deque()
        for s in self.seeds:
            s = s.strip()
            if s and not s.startswith("#"):
                queue.append((s, "page"))
        processed = 0
        while queue and processed < self.max_urls:
            url, kind = queue.popleft()
            if url in self.seen:
                continue
            self.seen.add(url)
            if not self.allowed(url):
                continue
            if self.rejected(url):
                self.skipped_filter.append(url)
                continue
            if not self.robots_ok(url):
                self.skipped_robots.append(url)
                self.log(f"  robots.txt impide: {url}")
                continue
            processed += 1

            local = self.existing(url)
            if local is not None:
                data = local.read_bytes()
                ctype = self._ctype_from_name(local.name)
                self.reused += 1
            else:
                got = self.fetch(url)
                if got is None:
                    continue
                data, ctype, final = got
                if not self.allowed(final):
                    self.log(f"  redirección fuera del ámbito, se omite: {url} -> {final}")
                    continue
                self.seen.add(final)
                dest = self.candidates(final, ctype)[0]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                local = dest
                self.fetched += 1
                self.log(f"[{processed}] {url}  ({len(data)} B)")

            # ¿hay que analizarlo?
            suffix = posixpath.splitext(local.name.split("%3F")[0])[1].lower()
            is_html = ctype == "text/html" or suffix in PAGE_EXT
            is_css = ctype == "text/css" or suffix == ".css"
            if not (is_html or is_css):
                if not suffix and data:
                    guess = sniff_ext(data)
                    is_html, is_css = guess == ".html", guess == ".css"
            if is_html or is_css:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = data.decode("latin-1")
                refs = self.links(text, url) if is_html else self.css_links(text, url)
                for ref, rkind in refs:
                    if ref not in self.seen:
                        queue.append((ref, rkind))
            if self.verbose and processed % 25 == 0:
                self.log(f"  …{processed} URL procesadas, {self.fetched} descargadas, "
                         f"{len(queue)} en cola")

        stats = {
            "urls_procesadas": processed,
            "descargadas": self.fetched,
            "reutilizadas_de_pasadas_anteriores": self.reused,
            "bytes": self.bytes,
            "omitidas_por_filtros": self.skipped_filter,
            "omitidas_por_robots": self.skipped_robots,
            "fallos": self.failed,
        }
        self.log(f"Rastreo terminado: {self.fetched} descargadas, {self.reused} ya estaban, "
                 f"{len(self.failed)} fallos, {self.bytes / 1048576:.1f} MiB")
        if self._log_fh:
            self._log_fh.close()
            self._log_fh = None
        return stats

    @staticmethod
    def _ctype_from_name(name: str) -> str:
        ext = posixpath.splitext(name.split("%3F")[0])[1].lower()
        return {
            ".html": "text/html", ".htm": "text/html", ".css": "text/css",
            ".js": "application/javascript", ".json": "application/json",
            ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
            ".woff2": "font/woff2", ".woff": "font/woff",
        }.get(ext, "")


def read_seeds(path: Path) -> list[str]:
    return [l.strip() for l in path.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def main(argv=None):
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Rastreador en Python puro (sustituye a wget).")
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--config", type=Path, default=here / "config.json")
    ap.add_argument("--seeds", type=Path, default=here / "seeds.txt")
    ap.add_argument("--log", type=Path, default=None)
    ap.add_argument("--ignore-robots", action="store_true")
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    c = Crawler(cfg, a.raw, read_seeds(a.seeds), log=a.log,
                ignore_robots=a.ignore_robots, fast=a.fast, verbose=not a.quiet)
    stats = c.run()
    if a.log:
        a.log.with_name("crawl-stats.json").write_text(
            json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
