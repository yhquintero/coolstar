#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mirror.py — Orquestador multiplataforma del espejado de coolstar.org.

Hace las tres fases en una sola pasada:
  1) rastreo  -> wget, o el rastreador en Python puro si wget no está (raw/)
  2) localize -> fusión de hosts + recursos externos + reescritura total (site/)
  3) verify   -> auditoría de que nada depende de Internet

Uso típico:
  python3 mirror.py                          # todo, en ./coolstar-offline
  python3 mirror.py --engine python          # SIN wget: sólo hace falta Python
  python3 mirror.py --dry-run                # imprime el plan / comando exacto
  python3 mirror.py --skip-crawl             # rehacer sólo las fases 2 y 3
  python3 mirror.py --workdir D:\\coolstar-offline

Reanudar tras un corte: vuelve a lanzar el mismo comando. wget usa --continue, el
motor Python reutiliza lo ya guardado y localize.py no repite trabajo hecho.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

WINGET_HINT = (
    "  winget install --id JernejSimoncic.Wget -e --source winget "
    "--accept-package-agreements --accept-source-agreements"
)


def refresh_path() -> None:
    """En Windows, trae al proceso el PATH actualizado del registro.

    Así se encuentra wget recién instalado con winget sin cerrar la terminal.
    """
    if os.name != "nt":
        return
    try:
        import winreg  # noqa: PLC0415
    except ImportError:
        return
    parts: list[str] = []
    for root, key in (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, r"Environment"),
    ):
        try:
            with winreg.OpenKey(root, key) as k:
                value, _ = winreg.QueryValueEx(k, "Path")
                parts.append(os.path.expandvars(str(value)))
        except OSError:
            continue
    if parts:
        os.environ["PATH"] = os.pathsep.join(parts + [os.environ.get("PATH", "")])


def find_wget(explicit: str | None = None) -> str | None:
    if explicit:
        return explicit
    refresh_path()
    for name in ("wget", "wget.exe", "wget64.exe"):
        p = shutil.which(name)
        if p:
            return p
    if os.name != "nt":
        for cand in ("/usr/bin/wget", "/usr/local/bin/wget", "/opt/homebrew/bin/wget"):
            if Path(cand).is_file():
                return cand
        return None

    local = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    home = Path.home()
    patterns = [
        # winget instala wget como paquete "portable"
        str(Path(local) / "Microsoft" / "WinGet" / "Links" / "wget.exe"),
        str(Path(local) / "Microsoft" / "WinGet" / "Packages" / "JernejSimoncic.Wget_*" / "**" / "wget.exe"),
        str(Path(local) / "Microsoft" / "WinGet" / "Packages" / "JernejSimoncic.Wget_*" / "wget.exe"),
        str(home / "scoop" / "shims" / "wget.exe"),
        str(home / "scoop" / "apps" / "wget" / "current" / "wget.exe"),
        r"C:\ProgramData\chocolatey\bin\wget.exe",
        r"C:\Program Files\Wget\wget.exe",
        r"C:\Program Files\Wget\bin\wget.exe",
        r"C:\Program Files (x86)\Wget\bin\wget.exe",
        r"C:\Program Files (x86)\GnuWin32\bin\wget.exe",
        r"C:\GnuWin32\bin\wget.exe",
    ]
    for pat in patterns:
        for hit in glob.glob(pat, recursive=True):
            if Path(hit).is_file():
                return hit
    return None


def wget_version(binary: str) -> tuple[int, ...]:
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, text=True,
                             timeout=20).stdout
        for t in out.split("\n", 1)[0].split():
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
    ap.add_argument("--engine", choices=("auto", "wget", "python"), default="auto",
                    help="motor de rastreo: wget, python (sin dependencias) o auto")
    ap.add_argument("--wget", dest="wget_bin", default=None, help="ruta a wget si no está en PATH")
    ap.add_argument("--dry-run", action="store_true", help="imprime el plan/comando y sale")
    ap.add_argument("--skip-crawl", "--skip-wget", dest="skip_crawl", action="store_true",
                    help="sólo localizar + verificar")
    ap.add_argument("--offline", action="store_true", help="localizar sin descargar nada nuevo")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--ignore-robots", action="store_true",
                    help="ignora robots.txt (por defecto SE RESPETA; úsalo sólo con permiso)")
    ap.add_argument("--fast", action="store_true", help="sin espera entre peticiones (no recomendado)")
    ap.add_argument("--cookies", type=Path, default=None,
                    help="cookies.txt exportado del navegador (sólo motor wget)")
    a = ap.parse_args(argv)

    cfg = json.loads(a.config.read_text(encoding="utf-8"))
    work = a.workdir.resolve()
    raw, site, logs = work / "raw", work / "site", work / "logs"
    for d in (raw, site, logs):
        d.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(HERE))

    if not a.skip_crawl:
        wget = find_wget(a.wget_bin)
        engine = a.engine
        if engine == "auto":
            engine = "wget" if wget else "python"
            if not wget:
                print("wget no está disponible -> uso el rastreador en Python puro.\n"
                      "No hace falta instalar nada más. (Si prefieres wget:\n"
                      f"{WINGET_HINT})\n")
        if engine == "wget" and not wget:
            print("No se encuentra 'wget'. Opciones:\n"
                  "  1) Seguir sin wget (recomendado en Windows):\n"
                  "       python mirror.py --engine python\n"
                  "  2) Instalar wget y reabrir la terminal:\n"
                  f"     {WINGET_HINT}\n"
                  "     (el --source winget evita el error 0x8a15003b del origen msstore)\n"
                  "  3) Linux: sudo apt install wget | macOS: brew install wget | o usar WSL\n",
                  file=sys.stderr)
            return 2

        print(f"=== FASE 1/3 · rastreo (motor: {engine}) ===")
        if engine == "wget":
            cmd = build_wget_cmd(cfg, wget, raw, a.seeds, logs / "wget.log",
                                 a.ignore_robots, a.fast, a.cookies)
            print(" ".join(("'" + c + "'") if (" " in c or "|" in c) else c for c in cmd))
            print(f"(registro completo en {logs / 'wget.log'})\n")
            if a.dry_run:
                return 0
            rc = subprocess.call(cmd)
            if rc not in (0, 8):
                print(f"wget terminó con código {rc}. Se continúa con lo descargado; "
                      "puedes reanudar relanzando el mismo comando.")
        else:
            from crawl import Crawler, read_seeds  # noqa: E402
            seeds = read_seeds(a.seeds)
            hosts = cfg["primary_hosts"] + cfg.get("site_subdomains", []) + cfg.get("wget_extra_hosts", [])
            print(f"Semillas: {len(seeds)} | hosts permitidos: {', '.join(hosts)}")
            print(f"Ritmo: {cfg['rate'].get('wait_seconds')} s entre peticiones, "
                  f"techo {cfg['rate'].get('limit_rate')} | robots.txt: "
                  f"{'IGNORADO' if a.ignore_robots else 'respetado'}")
            print(f"(registro en {logs / 'crawl.log'})\n")
            if a.dry_run:
                return 0
            crawler = Crawler(cfg, raw, seeds, log=logs / "crawl.log",
                              ignore_robots=a.ignore_robots, fast=a.fast)
            stats = crawler.run()
            (logs / "crawl-stats.json").write_text(
                json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")

    if a.dry_run:
        return 0

    print("\n=== FASE 2/3 · conversión a copia offline ===")
    from localize import Localizer  # noqa: E402

    loc = Localizer(cfg, raw, site, offline=a.offline, ignore_robots=a.ignore_robots)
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

    py = "py" if os.name == "nt" else "python3"
    print("\n" + "=" * 64)
    print(f"Copia lista en: {site}")
    print("Ábrela con un servidor local (recomendado):")
    print(f'  {py} "{HERE / "serve.py"}" --site "{site}" --port 8000')
    print("  -> http://localhost:8000/")
    print(f"O directamente: {(site / 'index.html').as_uri()}")
    print("=" * 64)
    return rc_verify if not a.no_verify else 0


if __name__ == "__main__":
    sys.exit(main())
