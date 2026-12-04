#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_tests.py — Prueba el pipeline completo contra un fixture que imita coolstar.org.

No sale a Internet: levanta un servidor HTTP local que hace de "sitio original"
para los recursos que wget no captura (fondos en CSS en línea, fuentes, imgur).

Ejecutar:  python3 mirror/tests/run_tests.py
"""

from __future__ import annotations

import functools
import http.server
import json
import shutil
import socketserver
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent))
sys.path.insert(0, str(TESTS))

import verify                                   # noqa: E402
from localize import Localizer, load_config     # noqa: E402
from make_fixture import build_raw, build_server_tree  # noqa: E402


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class LocalLocalizer(Localizer):
    """Redirige las descargas al servidor de pruebas local."""
    port = 0

    def url_for_fetch(self, url: str) -> str:
        u = urllib.parse.urlsplit(url)
        return f"http://127.0.0.1:{self.port}/{u.netloc}{u.path}" + (f"?{u.query}" if u.query else "")


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="coolstar-test-"))
        cls.raw = cls.tmp / "raw"
        cls.site = cls.tmp / "site"
        cls.srvroot = cls.tmp / "server"
        build_raw(cls.raw)
        build_server_tree(cls.srvroot)

        handler = functools.partial(Quiet, directory=str(cls.srvroot))
        socketserver.TCPServer.allow_reuse_address = True
        cls.httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

        cfg = load_config(TESTS.parent / "config.json")
        cfg["rate"]["asset_delay_seconds"] = 0
        LocalLocalizer.port = cls.port
        cls.loc = LocalLocalizer(cfg, cls.raw, cls.site, verbose=False)
        cls.report = cls.loc.run()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def read(self, rel):
        return (self.site / rel).read_text(encoding="utf-8")

    # ---------------------------------------------------------------- estructura
    def test_01_hosts_fusionados(self):
        self.assertTrue((self.site / "index.html").is_file())
        self.assertTrue((self.site / "chromebook/index.html").is_file())
        self.assertTrue((self.site / "electra/index.html").is_file())
        # el binario servido desde coolstar.org (sin www) cae en el mismo árbol
        self.assertTrue((self.site / "chromebook/downloads/drivers/alc5645 audio.exe").is_file())
        self.assertTrue((self.site / "_sites/chimera.coolstar.org/index.html").is_file())

    def test_02_enlace_entre_hosts_es_local(self):
        html = self.read("iOS.html")
        self.assertNotIn("https://coolstar.org/electra/", html)
        self.assertIn('href="electra/index.html"', html)
        self.assertIn("_sites/chimera.coolstar.org/index.html", html)

    def test_03_css_en_linea_y_fondos(self):
        html = self.read("chromebook/index.html")
        self.assertIn("url('../images/wallpaper-chromebook.jpg')", html)
        self.assertIn("url('../images/wallpaper-chromebook.webp')", html)
        self.assertTrue((self.site / "images/wallpaper-chromebook.jpg").is_file())
        self.assertTrue((self.site / "images/wallpaper-chromebook.webp").is_file())
        self.assertTrue((self.site / "images/wallpaper-windows.jpg").is_file())
        self.assertTrue((self.site / "images/wallpaper-yosemite.jpg").is_file())

    def test_04_cdn_y_fuentes_locales(self):
        html = self.read("chromebook/index.html")
        self.assertNotIn("https://cdnjs.cloudflare.com", html)
        self.assertNotIn("https://code.jquery.com", html)
        self.assertNotIn("https://fonts.googleapis.com", html)
        self.assertIn("_assets/cdnjs.cloudflare.com/ajax/libs/materialize/0.97.0/css/materialize.min.css", html)
        css = list((self.site / "_assets/fonts.googleapis.com").glob("css__q_*.css"))
        self.assertTrue(css, "el CSS de Google Fonts debe guardarse con extensión .css")
        body = css[0].read_text(encoding="utf-8")
        self.assertNotIn("https://fonts.gstatic.com", body)
        woff = list((self.site / "_assets/fonts.gstatic.com").rglob("*.woff2"))
        self.assertTrue(woff, "las fuentes woff2 deben descargarse")
        # el CSS del CDN referencia su fuente relativa
        mcss = (self.site / "_assets/cdnjs.cloudflare.com/ajax/libs/materialize/0.97.0/css/materialize.min.css")
        self.assertTrue(mcss.is_file())
        self.assertTrue((mcss.parent.parent / "font/roboto.woff2").is_file())

    def test_05_query_string_de_dispositivos(self):
        html = self.read("chromebook/windows.html")
        self.assertIn("windows-install.html?device=Kanix", html)
        self.assertIn("'windows-install.html?device='", html)  # el JS sigue funcionando

    def test_06_cloudflare_neutralizado(self):
        root = self.read("index.html")
        self.assertNotIn("rocket-loader", root)
        self.assertNotIn("data-cf-settings", root)
        self.assertIn("mailto:", root)
        self.assertNotIn("/cdn-cgi/l/email-protection", root)
        cb = self.read("chromebook/index.html")
        self.assertNotIn("text/rocketscript", cb)
        self.assertNotIn("data-rocketsrc", cb)
        self.assertIn('src="../_assets/code.jquery.com/jquery-2.1.1.min.js"', cb)
        self.assertNotIn("google-analytics", cb)

    def test_07_srcset_y_subdominio(self):
        cb = self.read("chromebook/index.html")
        self.assertIn("images/chromebooks-2024@2x.webp 2x", cb)
        ch = self.read("_sites/chimera.coolstar.org/index.html")
        self.assertIn('src="img/jumbotron.png"', ch)
        self.assertIn('href="css/style.css"', ch)
        self.assertNotIn("https://github.com/coolstar.png", ch)
        self.assertTrue((self.site / "_assets/github.com/coolstar.png").is_file())

    def test_08_enlaces_externos_se_conservan(self):
        ios = self.read("iOS.html")
        self.assertIn("https://github.com/coolstar/libhooker", ios)
        self.assertIn("https://taurine.app/", ios)
        el = self.read("electra/index.html")
        self.assertIn("https://github.com/coolstar/electra-ipas/raw/master/Electra1141-2.0.ipa", el)
        self.assertIn("https://www.patreon.com/bePatron?u=9345247", el)
        inst = self.read("chromebook/windows-install.html")
        self.assertIn("https://coolstar.org/chromebook/driverlicense/", inst)

    def test_09_binarios_con_espacios(self):
        inst = self.read("chromebook/windows-install.html")
        self.assertIn("downloads/drivers/alc5645%20audio.exe", inst)
        self.assertIn("downloads/firmwareutils/CBWinFlash.zip", inst)

    def test_10_auditoria_limpia(self):
        rc = verify.main(["--site", str(self.site),
                          "--report", str(self.tmp / "verif.json")])
        data = json.loads((self.tmp / "verif.json").read_text(encoding="utf-8"))
        self.assertEqual(data["enlaces_locales_rotos"], 0, data["rotos_detalle"][:10])
        self.assertEqual(data["recursos_externos_pendientes"], 0, data["recursos_externos_detalle"][:10])
        self.assertEqual(rc, 0)

    def test_11_idempotente(self):
        """Reejecutar la fase 2 no rompe nada ni vuelve a descargar."""
        before = len(self.loc.downloaded)
        cfg = load_config(TESTS.parent / "config.json")
        cfg["rate"]["asset_delay_seconds"] = 0
        LocalLocalizer.port = self.port
        loc2 = LocalLocalizer(cfg, self.raw, self.site, verbose=False)
        loc2.run()
        self.assertEqual(len(loc2.downloaded), 0, "no debería volver a descargar nada")
        self.assertEqual(len(self.loc.downloaded), before)
        rc = verify.main(["--site", str(self.site), "--report", str(self.tmp / "verif2.json")])
        self.assertEqual(rc, 0)

    def test_12_modo_offline_no_descarga(self):
        out = self.tmp / "site-offline"
        cfg = load_config(TESTS.parent / "config.json")
        loc = Localizer(cfg, self.raw, out, offline=True, verbose=False)
        loc.run()
        self.assertEqual(len(loc.downloaded), 0)
        html = (out / "chromebook/index.html").read_text(encoding="utf-8")
        # la reescritura funciona igual aunque el recurso no se pueda bajar
        self.assertIn("url('../images/wallpaper-chromebook.jpg')", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
