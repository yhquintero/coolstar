# Copia offline de coolstar.org

Kit para descargar **coolstar.org** completo y navegarlo sin conexión, con enlaces,
imágenes, estilos, fuentes y descargables apuntando a rutas locales.

👉 **Guía completa: [`mirror/GUIA.md`](mirror/GUIA.md)** — diagnóstico del sitio,
comandos exactos por sistema, alternativa con HTTrack, comprobaciones y limitaciones.

## Inicio rápido

Requisitos: `wget` ≥ 1.18 y Python ≥ 3.9 (sin dependencias externas).

**Linux / macOS**
```bash
sudo apt-get install -y wget python3      # macOS: brew install wget python3
./mirror/mirror.sh --workdir "$HOME/coolstar-offline"
```

**Windows (PowerShell nativo)**
```powershell
winget install --id JernejSimoncic.Wget -e
winget install --id Python.Python.3.12 -e
powershell -ExecutionPolicy Bypass -File .\mirror\mirror.ps1 -WorkDir D:\coolstar-offline
```
En WSL el procedimiento es idéntico al de Linux (`./mirror/mirror.sh`).

**Abrir la copia**
```bash
python3 mirror/serve.py --site ~/coolstar-offline/site --port 8000   # http://localhost:8000/
```

Si se interrumpe, relanza el mismo comando: reanuda donde iba.

## Por qué no basta un `wget -m -k -p`

Comprobado sobre el sitio real: usa rutas de raíz dentro de `<style>` en línea
(`url('/images/wallpaper-chromebook.jpg')`), mezcla `coolstar.org` y
`www.coolstar.org`, depende de cdnjs / code.jquery.com / Google Fonts
(`fonts.gstatic.com`) y tiene un subdominio propio. Ni wget ni HTTrack reescriben el
CSS en línea ni fusionan los dos hosts. Este kit añade esa fase.

## Piezas

| Fichero | Función |
|---|---|
| `mirror/mirror.py` | Orquestador: rastreo → conversión → auditoría (multiplataforma) |
| `mirror/mirror.sh` / `mirror.ps1` | Envoltorios Linux/macOS y Windows |
| `mirror/localize.py` | Fusiona hosts, baja recursos externos, reescribe HTML/CSS/JS a rutas locales |
| `mirror/verify.py` | Audita: enlaces rotos y recursos que aún dependen de Internet |
| `mirror/serve.py` | Servidor local con MIME correctos para `.webp` y `.woff2` |
| `mirror/config.json` | Hosts permitidos, exclusiones, ritmo de peticiones |
| `mirror/seeds.txt` | URLs de partida (incluye páginas poco enlazadas) |
| `mirror/tests/` | 12 tests contra un fixture con la estructura real del sitio |

```bash
python3 mirror/tests/run_tests.py     # OK: 12 tests, auditoría limpia
python3 mirror/mirror.py --dry-run    # muestra el comando wget exacto
```

## Aviso

Copia para uso personal y offline. El rastreo respeta `robots.txt`, va a ~1 petición/s
con techo de 400 kB/s y excluye el repositorio APT y la zona con login. El contenido
sigue siendo de su autor.
