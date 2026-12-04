#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_fixture.py — Genera un banco de pruebas que imita la estructura REAL de
coolstar.org (comprobada contra el sitio y contra el código fuente público
github.com/coolstar/chromebook-site).

Reproduce los casos difíciles:
  * mezcla de https://coolstar.org/… y https://www.coolstar.org/…
  * url('/images/…') dentro de <style> en línea (wget/HTTrack no lo reescriben)
  * CDN (cdnjs, code.jquery.com) y Google Fonts -> fonts.gstatic.com
  * nombres de fichero con query al estilo --restrict-file-names=windows
  * Cloudflare Rocket Loader + email-protection
  * enlaces windows-install.html?device=XXXX generados por JS
  * srcset con @2x/@3x y .webp
  * subdominio chimera.coolstar.org
  * binarios con espacios en el nombre servidos desde el host sin www

No contiene material del sitio: sólo HTML/CSS/JS de prueba con la misma forma.
"""

from __future__ import annotations

from pathlib import Path

CDN_CSS = """/*! fixture materialize */
@font-face{font-family:Roboto;src:url(../font/roboto.woff2) format("woff2");}
body{margin:0;font-family:Roboto,sans-serif}
.card{background:#fff}
"""

GFONTS_CSS = """@font-face {
  font-family: 'Ubuntu';
  font-style: normal;
  font-weight: 300;
  src: url(https://fonts.gstatic.com/s/ubuntu/v20/4iCv6KVjbNBYlgoC1CzjsGyN.woff2) format('woff2');
}
"""

ROOT_CSS = """body{font-family:"Segoe UI Light",Ubuntu,sans-serif;background:#111;color:#fff}
a{color:#4fc3f7}
.logo{background-image:url('images/logo-flat.png')}
"""

WIN11_CSS = """.main-panel{cursor:pointer}
.glyph{width:24px;height:24px}
.button-panel{background-image:url("icons/arrow-right.svg")}
"""

WIN11_JS = """$(document).ready(function(){
  var img = document.createElement("img");
  img.src = "icons/arrow-back.svg";
  var css = "/chromebook/win11.css";
  console.log("panel listo", css);
});
"""

CB_DATA = """var topManufacturers = ["acer","asus","ctl"];
var manufacturers = {"acer": {"Kanix": {"chipset": "meteorlake", "supported": true}}};
"""

ROOT_INDEX = """<!DOCTYPE html>
<html><head><title>CoolStar's Website</title>
<link href="css.css" rel="stylesheet" type="text/css">
<script src="/cdn-cgi/scripts/7d0fa10a/cloudflare-static/rocket-loader.min.js" data-cf-settings="abc123-|49"></script>
</head>
<body>
<img src="logo-flat.png" alt="CoolStar">
<h1>CoolStar</h1>
<a href="https://www.coolstar.org/iOS.html">iOS</a> |
<a href="https://www.coolstar.org/chromebook/">Chromebooks</a>
<a href="/cdn-cgi/l/email-protection#8feae2eee6e3cfeaf7eee2ffe3eaa1e0fde8">correo</a>
<script src="https://www.google-analytics.com/analytics.js"></script>
</body></html>
"""

IOS_HTML = """<!DOCTYPE html>
<html><head><title>CoolStar's iOS Work</title>
<link href="css.css" rel="stylesheet">
</head><body>
<img src="https://i.imgur.com/utAa628.png" alt="header">
<img src="ios-assets/taurine-logo.png">
<a href="https://coolstar.org/electra/">Electra</a>
<a href="https://chimera.coolstar.org/">Chimera</a>
<a href="https://github.com/coolstar/libhooker">libhooker</a>
<a href="https://taurine.app/">Taurine</a>
</body></html>
"""

CB_INDEX = """<!DOCTYPE html>
<html><head><title>Chromebook Modding work</title>
<link rel='preload' href='https://fonts.googleapis.com/css?family=Ubuntu:300&display=swap' type='text/css' as='style' onload="this.onload=null;this.rel='stylesheet'">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/materialize/0.97.0/css/materialize.min.css">
<script type="text/rocketscript" data-rocketsrc="https://code.jquery.com/jquery-2.1.1.min.js"></script>
<link href='../css.css' rel='stylesheet' type='text/css'>
<style type="text/css">
.bg-img {
  background-image: url('/images/wallpaper-chromebook.jpg');
  @supports (background-image: url('/images/wallpaper-chromebook.webp')) {
    background-image: url('/images/wallpaper-chromebook.webp');
  }
  background-size: cover;
}
</style>
</head><body>
<div class="bg-img"></div>
<picture>
  <source srcset="images/chromebooks-2024@3x.webp 3x, images/chromebooks-2024@2x.webp 2x, images/chromebooks-2024.webp 1x" type="image/webp">
  <img src="images/chromebooks-2024.png" alt="Chromebooks">
</picture>
<div class="card"><a href="windows.html">Windows 10/11</a></div>
<div class="card"><a href="macos.html">OS X en Acer C720</a></div>
<a href="https://forum.chrultrabook.com/">Soporte</a>
</body></html>
"""

CB_WINDOWS = """<!DOCTYPE html>
<html><head><title>Windows 10 or 11 on chromebooks</title>
<link rel="stylesheet" href="win11.css">
<script type="text/javascript" src="https://code.jquery.com/jquery-3.6.3.slim.js"></script>
<script src="win11.js"></script>
<script src="cbmodels-data.js"></script>
<style>#bg-image{background-image:url('../images/wallpaper-windows.jpg')}</style>
</head><body>
<div id="bg-image"></div>
<table id="chart"></table>
<script type="text/javascript">
for (var board in manufacturers.acer) {
  var a = document.createElement("a");
  a.href = 'windows-install.html?device=' + board;
  a.innerHTML = board;
  document.getElementById("chart").appendChild(a);
}
</script>
<a href="windows-install.html?device=Kanix">Acer Plus 714 (Kanix)</a>
<img src="intel.svg">
</body></html>
"""

CB_INSTALL = """<!DOCTYPE html>
<html><head><title>How to install Windows 10/11 on a Chromebook</title>
<link rel="stylesheet" href="win11.css">
<link rel='preload' href='https://fonts.googleapis.com/icon?family=Material+Icons&display=swap' type='text/css' as='style' onload="this.onload=null;this.rel='stylesheet'">
<script src="https://cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js" data-cfasync="false"></script>
<script src="win11.js" data-cfasync="false"></script>
<style>#bg-image{background-image:url('../images/wallpaper-windows.webp')}</style>
</head><body>
<i class="material-icons">developer_mode</i>
<img src="icons/arrow-left.svg">
<a href="https://coolstar.org/chromebook/downloads/drivers/alc5645%20audio.exe">Audio ALC5645</a>
<a href="https://coolstar.org/chromebook/downloads/firmwareutils/CBWinFlash.zip">CBWinFlash</a>
<a href="https://coolstar.org/chromebook/driverlicense/">Comprar drivers de audio HDMI</a>
<a href="windows.html">Volver</a>
<script>
function getUrlVars() {
  var vars = {};
  var parts = location.search.replace(/[?&]+([^=&]+)=([^&]*)/gi, function(m,key,value){ vars[key]=value; });
  return vars;
}
var device = getUrlVars()["device"];
</script>
</body></html>
"""

CB_MACOS = """<!DOCTYPE html>
<html><head><title>OS X 10.15.x for the Acer C720</title>
<link href='../css.css' rel='stylesheet'>
<style>.bg{background-image:url('/images/wallpaper-yosemite.jpg')}</style>
</head><body>
<img src="C720-macos.png">
<a href="index.html">Volver</a>
</body></html>
"""

ELECTRA = """<!DOCTYPE html>
<html><head><title>Electra</title><link href="../css.css" rel="stylesheet"></head>
<body>
<img src="Electra.png">
<a href="https://github.com/coolstar/electra-ipas/raw/master/Electra1141-2.0.ipa">Download</a>
<a href="https://www.coolstar.org/electra1112/">Electra 11.0-11.1.2</a>
<iframe src="https://www.patreon.com/bePatron?u=9345247"></iframe>
</body></html>
"""

CHIMERA = """<!DOCTYPE html>
<html><head><title>Chimera</title>
<link rel="stylesheet" href="/css/style.css">
</head><body>
<img src="/img/jumbotron.png">
<img src="https://github.com/coolstar.png">
<a href="https://getsileo.app/">Sileo</a>
</body></html>
"""


def write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def binary(p: Path, tag: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"FIXTURE\x00" + tag.encode())


def build_raw(raw: Path):
    """Árbol tal y como lo deja wget (raw/<host>/…)."""
    w = raw / "www.coolstar.org"
    write(w / "index.html", ROOT_INDEX)
    write(w / "iOS.html", IOS_HTML)
    write(w / "css.css", ROOT_CSS)
    binary(w / "logo-flat.png", "logo")
    binary(w / "images/logo-flat.png", "logo2")
    binary(w / "ios-assets/taurine-logo.png", "taurine")
    write(w / "chromebook/index.html", CB_INDEX)
    write(w / "chromebook/windows.html", CB_WINDOWS)
    write(w / "chromebook/windows-install.html", CB_INSTALL)
    write(w / "chromebook/macos.html", CB_MACOS)
    write(w / "chromebook/win11.css", WIN11_CSS)
    write(w / "chromebook/win11.js", WIN11_JS)
    write(w / "chromebook/cbmodels-data.js", CB_DATA)
    for name in ("chromebooks-2024.png", "chromebooks-2024.webp",
                 "chromebooks-2024@2x.webp", "chromebooks-2024@3x.webp"):
        binary(w / "chromebook/images" / name, name)
    binary(w / "chromebook/icons/arrow-right.svg", "right")
    binary(w / "chromebook/icons/arrow-left.svg", "left")
    binary(w / "chromebook/icons/arrow-back.svg", "back")
    binary(w / "chromebook/intel.svg", "intel")
    binary(w / "chromebook/C720-macos.png", "c720")
    write(w / "electra/index.html", ELECTRA)
    binary(w / "electra/Electra.png", "electra")

    # el host sin www aporta ficheros que no están en www (wget los guarda aparte)
    b = raw / "coolstar.org"
    binary(b / "chromebook/downloads/drivers/alc5645 audio.exe", "alc")
    binary(b / "chromebook/downloads/firmwareutils/CBWinFlash.zip", "cbwinflash")

    c = raw / "chimera.coolstar.org"
    write(c / "index.html", CHIMERA)
    binary(c / "img/jumbotron.png", "jumbo")
    write(c / "css/style.css", "body{background:#000;color:#fff}")

    cdn = raw / "cdnjs.cloudflare.com/ajax/libs/materialize/0.97.0"
    write(cdn / "css/materialize.min.css", CDN_CSS)
    binary(cdn / "font/roboto.woff2", "roboto")
    write(raw / "code.jquery.com/jquery-2.1.1.min.js", "/* jquery fixture */\n")
    write(raw / "code.jquery.com/jquery-3.6.3.slim.js", "/* jquery slim fixture */\n")
    write(raw / "cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js", "/* jquery 3.7 */\n")
    # nombre con query tal cual lo escribe wget --restrict-file-names=windows
    write(raw / "fonts.googleapis.com/css%3Ffamily=Ubuntu%3A300&display=swap", GFONTS_CSS)
    write(raw / "fonts.googleapis.com/icon%3Ffamily=Material+Icons&display=swap",
          "@font-face{font-family:'Material Icons';src:url(https://fonts.gstatic.com/s/materialicons/v143/flUhRq6tzZclQEJ-Vdg-IuiaDsNc.woff2) format('woff2');}")


def build_server_tree(root: Path):
    """Recursos que wget NO captura (CSS en línea, fuentes, imgur): los sirve el
    servidor de pruebas para exercised la descarga de la fase 2."""
    w = root / "www.coolstar.org"
    for name in ("wallpaper-chromebook.jpg", "wallpaper-chromebook.webp",
                 "wallpaper-windows.jpg", "wallpaper-windows.webp",
                 "wallpaper-yosemite.jpg"):
        binary(w / "images" / name, name)
    binary(root / "i.imgur.com/utAa628.png", "imgur")
    binary(root / "github.com/coolstar.png", "avatar")
    binary(root / "fonts.gstatic.com/s/ubuntu/v20/4iCv6KVjbNBYlgoC1CzjsGyN.woff2", "ubuntu")
    binary(root / "fonts.gstatic.com/s/materialicons/v143/flUhRq6tzZclQEJ-Vdg-IuiaDsNc.woff2", "icons")


PUBLICREPO = """<!DOCTYPE html>
<html><head><title>CoolStar's Repo</title><link href="/css.css" rel="stylesheet"></head>
<body><img src="/coolstar-xlarge.png"><h1>CoolStar's Repo</h1>
<p>Repo URL: https://coolstar.org/publicrepo/</p></body></html>
"""

ELECTRA1112 = """<!DOCTYPE html>
<html><head><title>Electra 11.0-11.1.2</title><link href="../css.css" rel="stylesheet"></head>
<body><img src="Header.png"><a href="../electra/">Volver</a></body></html>
"""

SDKS = "<html><head><title>SDKs</title></head><body>Prohibido por robots.txt</body></html>"

LOGIN = "<html><head><title>Login</title></head><body>CoolStar License Manager</body></html>"


def build_full_server_tree(root: Path):
    """Sitio completo servido por HTTP, para probar el rastreador en Python.

    Incluye lo que el rastreo debe respetar o excluir: robots.txt, el repositorio
    APT y la zona con login.
    """
    import shutil
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="fixture-raw-"))
    try:
        build_raw(tmp)
        for hostdir in tmp.iterdir():
            if hostdir.is_dir():
                shutil.copytree(hostdir, root / hostdir.name, dirs_exist_ok=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    build_server_tree(root)

    w = root / "www.coolstar.org"
    write(w / "robots.txt", "User-agent: *\nDisallow: /sdks.html\nDisallow: /privado/\n")
    write(w / "sdks.html", SDKS)
    write(w / "privado/index.html", "<html><body>No rastrear</body></html>")
    write(w / "publicrepo/index.html", PUBLICREPO)
    binary(w / "coolstar-xlarge.png", "xlarge")
    binary(w / "publicrepo/Packages.gz", "packages")
    binary(w / "publicrepo/debs/ejemplo_1.0_iphoneos-arm.deb", "deb")
    write(w / "chromebook/driverlicense/login.html", LOGIN)
    write(w / "electra1112/index.html", ELECTRA1112)
    binary(w / "electra1112/Header.png", "header")
    # Google Fonts se sirve sin extensión y con query, como en el sitio real
    write(root / "fonts.googleapis.com/css", GFONTS_CSS)
    write(root / "fonts.googleapis.com/icon",
          "@font-face{font-family:'Material Icons';src:url(https://fonts.gstatic.com/s/materialicons/v143/flUhRq6tzZclQEJ-Vdg-IuiaDsNc.woff2) format('woff2');}")
    # la portada enlaza a las zonas que deben quedar excluidas
    write(w / "index.html", ROOT_INDEX.replace(
        '<a href="https://www.coolstar.org/chromebook/">Chromebooks</a>',
        '<a href="https://www.coolstar.org/chromebook/">Chromebooks</a>\n'
        '<a href="/publicrepo/">Repo</a> · <a href="/sdks.html">SDKs</a> · '
        '<a href="/privado/">Privado</a> · '
        '<a href="https://coolstar.org/chromebook/driverlicense/">Licencias</a>'))


if __name__ == "__main__":
    import sys
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else "fixture")
    build_raw(dest / "raw")
    build_server_tree(dest / "server")
    print(f"Fixture creado en {dest}")
