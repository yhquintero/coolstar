#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mirror.py — Orquestador multiplataforma del espejado de coolstar.org.

Hace las tres fases en una sola pasada:
  1) wget  -> rastreo recursivo con recursos, ritmo moderado y reanudable  (raw/)
  2) localize.py -> fusión de hosts + recursos externos + reescritura total (site/)
  3) verify.py   -> auditoría de que nada depende de Internet

Uso típico:
  python3 mirror.py                      # todo, en ./coolstar-offline
  python3 mirror.py --dry-run            # sólo imprime el comando wget exacto
  python3 mirror.py --skip-wget          # rehacer sólo la fase 2 y 3
  python3 mirror.py --workdir D:\\coolstar-offline

Reanudar tras un corte: vuelve a lanzar el mismo comando (wget usa --continue y
localize.py no vuelve a descargar lo que ya está en site/).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def find_wget(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    for name in ("wget", "wget.exe", "wget64.exe"):
        p = shutil.which(name)
        if p:
            return p
    for cand in (r"C:\Program Files\Wget\wget.exe", r"C:\ProgramData\chocolatey\bin\wget.exe"):
        if Path(cand).is_file():
            return cand
    return None


def wget_version(binary: str) -> tuple[int, ...]:
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, text=True,
                             timeout=20).stdout
        token = out.split("\n", 1)[0].split()
        for t in token:
            if t[:1].isdigit() and "." in t:
                return tuple(int(x) for x in t.split(".") if x.isdigit())
    except Exception:
        pass
    return (0,)


def build_wget_cmd(cfg: dict, wget: str, raw: Path, seeds: Path, log: Path,
                   ignore_robots: bool, fast: bool, cookies: Path | None = None) -> list[str]:
    hosts = list(dict.fromkeys(cfg["primary_hosts"] + cfg.get("site_subdomains", [])
                               + cfg.get("wget_extra_hosts", [])))
    rate = cfg.get("rate", {})
    cmd = [
        wget,
        "--recursive", "--level=inf",
        "--page-requisites",
        "--adjust-extension",
        "--span-hosts", "--domains=" + ",".join(hosts),
        "--reject-regex=" + "|".join(cfg.get("reject_regex", [])),
        "--restrict-file-names=windows",   # nombres válidos también en Windows
        "--continue",                      # reanudar descargas cortadas
        "--tries=" + str(rate.get("tries", 3)),
        "--timeout=" + str(rate.get("timeout_seconds", 30)),
        "--waitretry=5",
        "--retry-connrefused",
        "--user-agent=" + cfg.get("user_agent", "Mozilla/5.0"),
        "--directory-prefix=" + str(raw),
        "--input-file=" + str(seeds),
        "--output-file=" + str(log),
    ]
    if not fast:
        cmd += ["--wait=" + str(rate.get("wait_seconds", 1.0))]
        if rate.get("random_wait", True):
            cmd += ["--random-wait"]
    if rate.get("limit_rate"):
        cmd += ["--limit-rate=" + str(rate["limit_rate"])]
    if ignore_robots:
        cmd += ["-e", "robots=off"]
    if cookies:
        cmd += ["--load-cookies=" + str(cookies)]
    if wget_version(wget) >= (1, 20):
        cmd += ["--retry-on-http-error=429,500,502,503,504"]
    cmd += ["https://" + cfg["canonical_host"] + "/"]
    return cmd


def main(argv=None):
    ap = argparse.ArgumentParser(description="Espeja coolstar.org para uso offline.")
    ap.add_argument("--workdir", type=Path, default=Path.cwd() / "coolstar-offline")
    ap.add_argument("--config", type=Path, default=HERE / "config.json")
    ap.add_argument("--seeds", type=Path, default=HERE / "seeds.txt")
    ap.add_argument("--wget", dest="wget_bin", default=None, help="ruta a wget si no está en PATH")
    ap.add_argument("--dry-run", action="store_true", help="imprime el comando wget y sale")
    ap.add_argument("--skip-wget", action="store_true", help="sólo localizar + verificar")
    ap.add_argument("--offline", action="store_true", help="localizar sin descargar nada nuevo")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--ignore-robots", action="store_true",
                    help="ignora robots.txt (por defecto SE RESPETA; úsalo sólo con permiso)")
    ap.add_argument("--fast", action="store_true", help="sin espera entre peticiones (no recomendado)")
    ap.add_argument("--cookies", type=Path, default=None,
                    help="cookies.txt exportado del navegador (si Cloudflare pide verificación)")
    a = ap.parse_args(argv)

    cfg = json.loads(a.config.read_text(encoding="utf-8"))
    work = a.workdir.resolve()
    raw, site, logs = work / "raw", work / "site", work / "logs"
    for d in (raw, site, logs):
        d.mkdir(parents=True, exist_ok=True)

    wget = find_wget(a.wget_bin)
    if not a.skip_wget:
        if not wget:
            print("No se encuentra 'wget'.\n"
                  "  Linux:   sudo apt install wget   |   sudo dnf install wget\n"
                  "  macOS:   brew install wget\n"
                  "  Windows: winget install --id JernejSimoncic.Wget -e   (o usa WSL)\n",
                  file=sys.stderr)
            return 2
        cmd = build_wget_cmd(cfg, wget, raw, a.seeds, logs / "wget.log",
                             a.ignore_robots, a.fast, a.cookies)
        print("=== FASE 1/3 · rastreo con wget ===")
        print(" ".join(("'" + c + "'") if (" " in c or "|" in c) else c for c in cmd))
        print(f"(registro completo en {logs / 'wget.log'})\n")
        if a.dry_run:
            return 0
        rc = subprocess.call(cmd)
        # wget: 0 ok, 8 error del servidor (404 puntuales) -> seguimos igualmente
        if rc not in (0, 8):
            print(f"wget terminó con código {rc}. Se continúa con lo descargado; "
                  "puedes reanudar relanzando el mismo comando.")

    if a.dry_run:
        return 0

    print("\n=== FASE 2/3 · conversión a copia offline ===")
    sys.path.insert(0, str(HERE))
    from localize import Localizer  # noqa: E402

    loc = Localizer(cfg, raw, site, offline=a.offline)
    rep = loc.run()
    (work / "informe-localizacion.json").write_text(
        json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Recursos extra descargados (CSS en línea, fuentes, CDN): {rep['recursos_descargados_extra']}")
    print(f"Informe: {work / 'informe-localizacion.json'}")

    rc_verify = 0
    if not a.no_verify:
        print("\n=== FASE 3/3 · auditoría offline ===")
        import verify  # noqa: E402
        rc_verify = verify.main(["--site", str(site), "--config", str(a.config),
                                 "--report", str(work / "informe-verificacion.json")])

    print("\n" + "=" * 64)
    print(f"Copia lista en: {site}")
    print("Ábrela con un servidor local (recomendado):")
    print(f'  python3 "{HERE / "serve.py"}" --site "{site}" --port 8000')
    print("  -> http://localhost:8000/")
    print(f"O directamente: {(site / 'index.html').as_uri()}")
    print("=" * 64)
    return rc_verify if not a.no_verify else 0


if __name__ == "__main__":
    sys.exit(main())
