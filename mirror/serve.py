#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
serve.py — Servidor local mínimo para la copia offline.

Recomendado frente a abrir los ficheros con doble clic: así funcionan las query
string (?device=XXXX de la guía de Windows), las rutas de raíz y el JS sin
restricciones de origen 'file://'.

Uso:
  python3 serve.py --site site --port 8000
Luego abre http://localhost:8000/
"""

from __future__ import annotations

import argparse
import functools
import http.server
import mimetypes
import socketserver
from pathlib import Path


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):  # menos ruido
        if "404" in (args[1] if len(args) > 1 else ""):
            super().log_message(fmt, *args)


def main():
    for ext, mime in {
        ".webp": "image/webp", ".avif": "image/avif", ".woff": "font/woff",
        ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
        ".js": "text/javascript", ".mjs": "text/javascript", ".json": "application/json",
        ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json",
    }.items():
        mimetypes.add_type(mime, ext)

    ap = argparse.ArgumentParser(description="Sirve la copia offline en local.")
    ap.add_argument("--site", type=Path, default=Path("site"))
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--bind", default="127.0.0.1")
    a = ap.parse_args()

    site = a.site.resolve()
    if not site.is_dir():
        raise SystemExit(f"No existe el directorio {site}")
    handler = functools.partial(Handler, directory=str(site))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer((a.bind, a.port), handler) as httpd:
        print(f"Sirviendo {site}")
        print(f"Abre  http://{'localhost' if a.bind in ('127.0.0.1', '0.0.0.0') else a.bind}:{a.port}/")
        print("Ctrl+C para parar.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServidor detenido.")


if __name__ == "__main__":
    main()
