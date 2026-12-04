#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify.py — Audita la copia offline: ¿queda algún recurso apuntando a Internet?
¿hay enlaces internos rotos?

Uso:
  python3 verify.py --site site [--report informe-verificacion.json]

Código de salida: 0 = copia autosuficiente, 1 = hay recursos externos o rotos.
Los enlaces de navegación a sitios ajenos (GitHub, Patreon, Intel…) NO cuentan
como fallo: es normal que sigan apuntando al sitio original.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import sys
import urllib.parse
from collections import Counter
from pathlib import Path

from localize import (ASSET_EXT, CSS_EXT, HTML_EXT, JS_EXT, RE_ATTR, RE_CSS_IMPORT,
                      RE_CSS_URL, RE_JS_STRING, RE_SCRIPT_BLOCK, RE_STYLE_BLOCK,
                      RE_TAG, TEXT_EXT, load_config)

ATTRS = {"href", "src", "srcset", "data-src", "poster", "background", "xlink:href", "data"}


def refs_in_html(text: str):
    """Devuelve (referencia, tipo) para cada URL de un HTML."""
    out = []
    for m in RE_SCRIPT_BLOCK.finditer(text):
        if m.group(2).strip():
            out.extend(refs_in_js(m.group(2)))
    body = RE_SCRIPT_BLOCK.sub(lambda m: m.group(1) + m.group(3), text)
    styles = []
    for m in RE_STYLE_BLOCK.finditer(body):
        styles.append(m.group(2))
    body = RE_STYLE_BLOCK.sub(lambda m: m.group(1) + m.group(3), body)
    for tag in RE_TAG.finditer(body):
        for am in RE_ATTR.finditer(tag.group(0)):
            name = am.group(1).lower()
            val = am.group(3)
            val = val[1:-1] if val[:1] in ("'", '"') else val
            if name == "style":
                styles.append(val)
            elif name in ATTRS:
                if name.endswith("srcset"):
                    for cand in val.split(","):
                        cand = cand.strip().split(None, 1)
                        if cand:
                            out.append((cand[0], "asset"))
                else:
                    tname = tag.group(0).lower()
                    if tname.startswith(("<iframe", "<frame")):
                        kind = "frame"
                    elif name == "href" and tname.startswith(("<a ", "<area")):
                        kind = "link"
                    else:
                        kind = "asset"
                    out.append((val, kind))
    for css in styles:
        out.extend(refs_in_css(css))
    return out


def refs_in_css(text: str):
    out = [(m.group(2), "asset") for m in RE_CSS_URL.finditer(text)]
    out += [(m.group(2), "asset") for m in RE_CSS_IMPORT.finditer(text)]
    return out


def refs_in_js(text: str):
    out = []
    for m in RE_JS_STRING.finditer(text):
        inner = m.group(1)[1:-1]
        if inner.startswith(("http://", "https://", "//", "/")) or posixpath.splitext(inner.split("?")[0])[1].lower() in ASSET_EXT:
            out.append((inner, "asset"))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Audita una copia offline.")
    here = Path(__file__).resolve().parent
    ap.add_argument("--site", required=True, type=Path)
    ap.add_argument("--config", type=Path, default=here / "config.json")
    ap.add_argument("--report", type=Path, default=None)
    ap.add_argument("--max-list", type=int, default=25)
    a = ap.parse_args(argv)

    load_config(a.config)          # valida que la configuración existe y es JSON
    site = a.site.resolve()
    if not site.is_dir():
        print(f"No existe {site}", file=sys.stderr)
        return 2

    broken: list[tuple[str, str]] = []
    external_assets: list[tuple[str, str]] = []
    external_frames: list[tuple[str, str]] = []
    external_links = Counter()
    checked = 0
    pages = 0

    for f in sorted(site.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in TEXT_EXT:
            continue
        ext = f.suffix.lower()
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if ext in HTML_EXT or ext in (".svg", ".xml"):
            refs = refs_in_html(text)
            pages += 1 if ext in HTML_EXT else 0
        elif ext in CSS_EXT:
            refs = refs_in_css(text)
        elif ext in JS_EXT or ext == ".json":
            refs = refs_in_js(text)
        else:
            refs = []
        relpage = f.relative_to(site).as_posix()
        for ref, kind in refs:
            ref = ref.strip()
            if not ref or ref.startswith(("#", "data:", "mailto:", "tel:", "javascript:", "about:", "blob:")):
                continue
            if ref.startswith("<") or ref.startswith("@@"):
                continue
            low = ref.lower()
            if low.startswith(("http://", "https://", "//")):
                u = urllib.parse.urlsplit(ref if not ref.startswith("//") else "https:" + ref)
                host = u.netloc.lower().split(":")[0]
                # todo recurso (src, link stylesheet, url(), srcset) debe ser local;
                # los <a href> a otros sitios son navegación y se dejan tal cual
                if kind == "asset":
                    external_assets.append((relpage, ref))
                elif kind == "frame":
                    external_frames.append((relpage, ref))
                else:
                    external_links[host] += 1
                continue
            # referencia local
            target = ref.split("#", 1)[0].split("?", 1)[0]
            if not target:
                continue
            target = urllib.parse.unquote(target)
            dest = (f.parent / target).resolve()
            checked += 1
            if dest.is_dir():
                dest = dest / "index.html"
            if not dest.exists():
                broken.append((relpage, ref))

    report = {
        "paginas_html": pages,
        "referencias_locales_comprobadas": checked,
        "enlaces_locales_rotos": len(broken),
        "rotos_detalle": broken[:400],
        "recursos_externos_pendientes": len(external_assets),
        "recursos_externos_detalle": external_assets[:400],
        "marcos_externos": external_frames[:100],
        "enlaces_externos_de_navegacion": dict(external_links.most_common()),
    }
    rp = a.report or (site.parent / "informe-verificacion.json")
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Páginas HTML: {pages}")
    print(f"Referencias locales comprobadas: {checked}")
    print(f"Enlaces locales rotos: {len(broken)}")
    for p, r in broken[: a.max_list]:
        print(f"   ROTO  {p} -> {r}")
    print(f"Recursos externos aún apuntando a Internet: {len(external_assets)}")
    for p, r in external_assets[: a.max_list]:
        print(f"   EXTERNO  {p} -> {r}")
    if external_frames:
        print(f"Marcos (iframe) de terceros que no se pueden archivarse: {len(external_frames)}")
        for p, r in external_frames[:5]:
            print(f"   IFRAME  {p} -> {r}")
    if external_links:
        print("Enlaces de navegación a otros sitios (normal que sigan siendo externos):")
        for h, n in external_links.most_common(10):
            print(f"   {h}: {n}")
    print(f"Informe: {rp}")
    ok = not broken and not external_assets
    print("RESULTADO: " + ("copia autosuficiente ✔" if ok else "revisa los puntos anteriores ✖"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
