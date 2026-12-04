# Copia offline completa de coolstar.org — guía operativa

Guía probada el **2026-12-04**. Todo lo afirmado sobre el sitio está marcado como
**[verificado]** (comprobado navegando el sitio o leyendo su código fuente público)
o **[no verificado]** (no pude comprobarlo desde este entorno).

---

## 1. Cómo está construido el sitio (diagnóstico)

| Aspecto | Hallazgo | Estado |
|---|---|---|
| Tipo de sitio | HTML estático servido tal cual. No es una SPA ni hay renderizado en servidor. | [verificado] |
| Parte dinámica | La guía de Windows (`/chromebook/windows-install.html`) se construye **en el navegador** con jQuery + `cbmodels-data.js`; el modelo elegido viaja en la query `?device=XXXX` y se lee con `location.search`. | [verificado] |
| Código fuente público | La sección Chromebook está en `github.com/coolstar/chromebook-site` (permite ver el HTML/CSS/JS real). El resto del sitio no tiene repo público. | [verificado] |
| Hosts | El HTML mezcla `https://www.coolstar.org/…` y `https://coolstar.org/…`. `coolstar.org` redirige a `www.coolstar.org`. | [verificado] |
| Subdominio | `chimera.coolstar.org` es un sitio independiente con su propio CSS e imágenes. | [verificado] |
| CDN imprescindibles | `cdnjs.cloudflare.com` (Materialize 0.97.0, jQuery 3.7.1, jQuery UI 1.13.2) y `code.jquery.com` (jQuery 2.1.1 y 3.6.3 slim). | [verificado] |
| Tipografías | Google Fonts: Ubuntu 300, Source Sans Pro 300 y **Material Icons**. El CSS de `fonts.googleapis.com` apunta a ficheros `.woff2` en `fonts.gstatic.com`. Si no se bajan, los iconos salen como palabras sueltas (`menu`, `info`, `developer_mode`). | [verificado] |
| Imágenes externas | `i.imgur.com` (cabeceras de iOS y Electra 11.1.2), `github.com/<usuario>.png` (avatares de créditos en Chimera). | [verificado] |
| **Rutas de raíz en CSS en línea** | `background-image: url('/images/wallpaper-chromebook.jpg')` (y `.webp`), `/images/wallpaper-windows.jpg`, `/images/wallpaper-yosemite.jpg`, dentro de bloques `<style>` del propio HTML. | [verificado] |
| Descargables propios | `/chromebook/downloads/drivers/*.exe`, `*.zip`, `/chromebook/downloads/firmwareutils/CBWinFlash.zip`, `/chromebook/windows-rwl/install-rwl.sh`. `/chromebook/downloads/` **no** tiene listado público. | [verificado] |
| Repositorio APT | `/publicrepo/` es un repositorio de paquetes (miles de `.deb`). Su portada sí es una página normal. | [verificado] |
| Zona con servidor | `/chromebook/driverlicense/` redirige a `login.html`: gestor de licencias con login, registro y Patreon. `/chromebook/updater/updater.php` es un endpoint PHP. | [verificado] |
| robots.txt | `User-agent: *` / `Disallow: /sdks.html`. Nada más. | [verificado] |
| Cloudflare | El HTML lleva atributos `data-cfasync="false"`, propios de Rocket Loader. | [verificado indicios] / [no verificado si sigue activo hoy] |

**Consecuencia práctica:** un `wget -m -k -p` normal **no basta**. Deja fuera los
fondos declarados en `<style>` en línea (ni los descarga ni los reescribe), mantiene
dos árboles separados para `coolstar.org` y `www.coolstar.org`, y no neutraliza
Rocket Loader. Por eso el método recomendado añade una fase de post-proceso.

### Lo que no pude verificar
- Cabeceras HTTP exactas (`Server`, caché, redirecciones concretas) y si Cloudflare
  presenta un desafío JS a clientes que no son navegador.
- Si Rocket Loader y la ofuscación de email están activos **hoy** (el código los
  neutraliza sólo si aparecen; es inocuo si no).
- El tamaño total del sitio y el número exacto de páginas: no existe `sitemap.xml`
  (devuelve error) y puede haber páginas huérfanas no enlazadas desde ninguna parte.
- Cualquier contenido detrás del login de `driverlicense`.
- **No pude ejecutar la descarga real desde este entorno** (la salida de red está
  restringida). El pipeline está probado con un banco de pruebas que replica la
  estructura real del sitio (`mirror/tests/`, 12 tests), no contra el sitio en vivo.

---

## 2. Método recomendado y por qué

**Rastreo (wget o `crawl.py`) + `localize.py` (conversión) + `verify.py` (auditoría).**

- **wget** porque el sitio es estático y enlazado: la recursión clásica lo cubre
  entero, y wget trae de serie reanudación (`--continue`), control de ritmo
  (`--wait --random-wait --limit-rate`) y captura de recursos (`--page-requisites`).
  HTTrack también sirve, pero wget es más predecible con los CDN y más fácil de
  reanudar sin caché propia.
- **`crawl.py`** es el mismo rastreo escrito en Python puro, para cuando wget no
  está instalado (caso típico en Windows). Mismas exclusiones, mismo ritmo, mismo
  respeto de `robots.txt`, misma estructura de salida `raw/<host>/…`, y una ventaja:
  analiza el CSS dentro de `<style>`, así que los fondos se descargan ya en la fase 1.
- **`localize.py`** hace lo que ni wget ni HTTrack hacen: fusiona `coolstar.org` +
  `www.coolstar.org` en un solo árbol, reescribe `url()` dentro de `<style>` y de
  atributos `style=`, baja los recursos que sólo aparecen ahí (los fondos), sigue la
  cadena Google Fonts → `fonts.gstatic.com`, conserva las query `?device=`, convierte
  `srcset`, mantiene los subdominios en `_sites/` y neutraliza Cloudflare.
- **`verify.py`** demuestra que la copia es autosuficiente: cuenta enlaces locales
  rotos y recursos que aún apuntan a Internet.

No hace falta un navegador headless: no hay contenido que dependa de renderizado
para existir (la tabla de dispositivos se genera con datos que ya están en
`cbmodels-data.js`, que sí se descarga).

---

## 3. Ejecución — una sola pasada

El procedimiento es **idéntico en los tres sistemas**; sólo cambian la instalación
de dependencias y el envoltorio.

**Requisitos: sólo Python ≥ 3.9** (sin librerías externas). `wget` ≥ 1.18 es
**opcional**: si está instalado se usa por defecto, y si no, el kit rastrea con su
propio motor en Python (`crawl.py`), que produce el mismo resultado. En Windows esto
evita por completo el problema de instalar wget.

| Motor | Cuándo | Comando |
|---|---|---|
| `auto` (por defecto) | usa wget si existe, si no Python | `mirror.py` |
| `python` | **sólo Python**, sin instalar nada más | `mirror.py --engine python` |
| `wget` | forzar wget | `mirror.py --engine wget` |

### 3.1 Linux

```bash
sudo apt-get update && sudo apt-get install -y wget python3     # Debian/Ubuntu
# sudo dnf install -y wget python3                              # Fedora
cd ruta/al/repo                       # carpeta que contiene mirror/
./mirror/mirror.sh --workdir "$HOME/coolstar-offline"
```

### 3.2 macOS

```bash
brew install wget python3
cd ruta/al/repo
./mirror/mirror.sh --workdir "$HOME/coolstar-offline"
```

> Usa el `wget` de Homebrew, no `curl`: macOS no trae wget.

### 3.3 Windows — opción A (recomendada): WSL

```powershell
wsl --install -d Ubuntu     # si aún no tienes WSL; reinicia y abre Ubuntu
```
Y dentro de Ubuntu, exactamente los comandos de Linux. La copia queda en tu home
de WSL y es accesible desde Windows en `\\wsl$\Ubuntu\home\<usuario>\coolstar-offline`.

### 3.4 Windows — opción B: nativo (PowerShell)

**Paso 1 — Python (lo único imprescindible).** Añade siempre `--source winget`:

```powershell
winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
```

> **¿Por qué `--source winget`?** Sin él, winget consulta también el origen
> `msstore`, que puede responder `0x8a15003b : Rest API internal error`. Ese fallo es
> del servicio de Microsoft Store, no de tu equipo: al fijar `--source winget` la
> búsqueda se hace sólo en el origen que sí funciona y la instalación continúa.
> Si el aviso persiste, puedes desactivar ese origen: `winget source remove --name msstore`
> (se restaura con `winget source reset --force`).

**Paso 2 — lanzar el kit.** No hace falta wget:

```powershell
cd D:\Proyectos\Github\coolstar
powershell -ExecutionPolicy Bypass -File .\mirror\mirror.ps1 -WorkDir D:\coolstar-offline
```

`mirror.ps1` refresca el `PATH` desde el registro, así que **no necesitas cerrar y
reabrir la terminal** después de instalar Python. Si detecta que falta wget, avisa y
sigue con el motor de Python. Para forzarlo explícitamente:

```powershell
py .\mirror\mirror.py --engine python --workdir D:\coolstar-offline
```

**Paso 3 (opcional) — wget.** Sólo si lo prefieres:

```powershell
winget install --id JernejSimoncic.Wget -e --source winget --accept-package-agreements --accept-source-agreements
```

Es un paquete *portable*: se instala en
`%LOCALAPPDATA%\Microsoft\WinGet\Packages\JernejSimoncic.Wget_…\wget.exe` con un
acceso en `%LOCALAPPDATA%\Microsoft\WinGet\Links`. El kit busca ahí automáticamente,
además de en el `PATH`, GnuWin32, Chocolatey y Scoop.

### 3.5 Qué hace el comando

1. **Fase 1** — rastreo desde las semillas de `mirror/seeds.txt`, con 1 s de espera
   media entre peticiones y 400 kB/s de techo, guardando en `raw/`. Con wget o con
   `crawl.py`; este último además analiza el CSS en línea, así que los fondos se
   bajan ya en esta fase.
2. **Fase 2** — `localize.py` construye `site/`: fusiona hosts, baja lo que falte
   (fondos, fuentes, CDN) y reescribe todas las referencias a rutas relativas.
3. **Fase 3** — `verify.py` audita. Salida esperada: `RESULTADO: copia autosuficiente ✔`.

Resultado:

```
coolstar-offline/
├── raw/                      # rastreo en bruto por host (caché reanudable)
├── site/                     # <-- LA COPIA. Esto es lo que se abre y se guarda
│   ├── index.html
│   ├── iOS.html, css.css, images/, ios-assets/
│   ├── chromebook/ …         # incluye downloads/ con .exe y .zip
│   ├── electra/, electra1112/, publicrepo/
│   ├── _sites/chimera.coolstar.org/
│   └── _assets/<host>/…      # CDN, Google Fonts, imgur, avatares
├── logs/wget.log
├── informe-localizacion.json
├── informe-verificacion.json
└── mapa-recursos.json        # qué recurso externo quedó en qué fichero local
```

### 3.6 Reanudar si se corta

Vuelve a lanzar **el mismo comando**. wget usa `--continue`, el motor Python
reutiliza los ficheros ya guardados (los lee de disco y sólo pide lo que falta) y
`localize.py` no vuelve a descargar lo que ya está en `site/` ni deshace lo ya
convertido. Para repetir sólo la conversión y la auditoría, sin red:

```bash
python3 mirror/mirror.py --workdir "$HOME/coolstar-offline" --skip-crawl --offline
```
(`--skip-wget` sigue funcionando como alias.)

### 3.7 Ver el plan o el comando exacto sin ejecutarlo

```bash
python3 mirror/mirror.py --dry-run                    # motor que toque
python3 mirror/mirror.py --engine wget --dry-run      # comando wget literal
python3 mirror/mirror.py --engine python --dry-run    # semillas, hosts y ritmo
```

---

## 4. Los comandos "a mano" (si prefieres no usar el orquestador)

### 4.1 Fase 1 — wget (Linux/macOS)

```bash
mkdir -p ~/coolstar-offline/raw ~/coolstar-offline/site ~/coolstar-offline/logs
wget \
  --recursive --level=inf \
  --page-requisites \
  --adjust-extension \
  --span-hosts \
  --domains=www.coolstar.org,coolstar.org,chimera.coolstar.org,cdnjs.cloudflare.com,code.jquery.com,fonts.googleapis.com,fonts.gstatic.com,cdn.jsdelivr.net,maxcdn.bootstrapcdn.com,ajax.googleapis.com \
  --reject-regex='/publicrepo/.+|/chromebook/driverlicense/|/chromebook/updater/|/sdks\.html|/cdn-cgi/|\?device=|\.(deb|udeb|ddeb)(\?|$)' \
  --restrict-file-names=windows \
  --continue --tries=3 --timeout=30 --waitretry=5 --retry-connrefused \
  --wait=1 --random-wait --limit-rate=400k \
  --user-agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36' \
  --directory-prefix="$HOME/coolstar-offline/raw" \
  --input-file=mirror/seeds.txt \
  --output-file="$HOME/coolstar-offline/logs/wget.log" \
  https://www.coolstar.org/
```

Qué hace cada opción relevante:

| Opción | Para qué |
|---|---|
| `--recursive --level=inf` | recorre todo el sitio enlazado |
| `--page-requisites` | baja imágenes, CSS, JS y fuentes necesarios para pintar cada página |
| `--span-hosts --domains=…` | permite salir **sólo** a los hosts listados (subdominio + CDN) |
| `--reject-regex=…` | evita el repositorio APT, la app de licencias, el endpoint PHP y `sdks.html` |
| `--adjust-extension` | guarda como `.html` lo que se sirve sin extensión |
| `--restrict-file-names=windows` | nombres de fichero válidos también en Windows |
| `--continue` | reanuda descargas interrumpidas |
| `--wait=1 --random-wait --limit-rate=400k` | ritmo moderado, no saturar el servidor |
| `--tries=3 --timeout=30 --waitretry=5` | tolerancia a fallos puntuales |

**Deliberadamente no se usa `--convert-links` aquí**: la conversión la hace
`localize.py`, que necesita las URL originales para resolver bien los recursos.

### 4.2 Fase 1 — wget (Windows PowerShell, una sola línea)

En PowerShell la barra invertida **no** continúa líneas: pega el comando entero.

```powershell
mkdir D:\coolstar-offline\raw, D:\coolstar-offline\site, D:\coolstar-offline\logs -Force
wget.exe --recursive --level=inf --page-requisites --adjust-extension --span-hosts --domains=www.coolstar.org,coolstar.org,chimera.coolstar.org,cdnjs.cloudflare.com,code.jquery.com,fonts.googleapis.com,fonts.gstatic.com,cdn.jsdelivr.net,maxcdn.bootstrapcdn.com,ajax.googleapis.com --reject-regex="/publicrepo/.+|/chromebook/driverlicense/|/chromebook/updater/|/sdks\.html|/cdn-cgi/|\?device=|\.(deb|udeb|ddeb)(\?|$)" --restrict-file-names=windows --continue --tries=3 --timeout=30 --waitretry=5 --retry-connrefused --wait=1 --random-wait --limit-rate=400k --user-agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36" --directory-prefix="D:\coolstar-offline\raw" --input-file="mirror\seeds.txt" --output-file="D:\coolstar-offline\logs\wget.log" https://www.coolstar.org/
```

### 4.3 Fase 1 sin wget (Python puro, cualquier sistema)

```bash
python3 mirror/crawl.py --raw ~/coolstar-offline/raw --seeds mirror/seeds.txt --log ~/coolstar-offline/logs/crawl.log
```
```powershell
py mirror\crawl.py --raw D:\coolstar-offline\raw --seeds mirror\seeds.txt --log D:\coolstar-offline\logs\crawl.log
```

Mismas garantías que la fase 1 con wget: lista de hosts permitidos, exclusiones,
respeto de `robots.txt`, 1 s entre peticiones, techo de 400 kB/s, reintentos y
reanudación (si el fichero ya está en `raw/`, no se vuelve a pedir).

### 4.4 Fases 2 y 3 (igual en los tres sistemas)

```bash
python3 mirror/localize.py --raw ~/coolstar-offline/raw --out ~/coolstar-offline/site
python3 mirror/verify.py   --site ~/coolstar-offline/site
```
```powershell
py mirror\localize.py --raw D:\coolstar-offline\raw --out D:\coolstar-offline\site
py mirror\verify.py   --site D:\coolstar-offline\site
```

### 4.5 Atajo de una sola orden con wget (fidelidad parcial)

Si sólo quieres algo rápido y aceptas perder los fondos y parte de los iconos:

```bash
wget --mirror --convert-links --adjust-extension --page-requisites \
     --span-hosts --domains=www.coolstar.org,coolstar.org,chimera.coolstar.org,cdnjs.cloudflare.com,code.jquery.com,fonts.googleapis.com,fonts.gstatic.com \
     --reject-regex='/publicrepo/.+|/chromebook/driverlicense/|\?device=' \
     --wait=1 --random-wait --limit-rate=400k --continue \
     -P ~/coolstar-quick https://www.coolstar.org/
```
Aun así, pasar `localize.py` por encima mejora el resultado.

---

## 5. Alternativa con HTTrack

Mismo resultado si se le indica **que no convierta los enlaces** (`-K`) y se ejecuta
después `localize.py`. Instalación: `sudo apt install httrack` / `brew install httrack`
/ WinHTTrack desde httrack.com.

```bash
httrack "https://www.coolstar.org/" -O "$HOME/coolstar-offline/httrack" \
  "+https://www.coolstar.org/*" "+https://coolstar.org/*" "+https://chimera.coolstar.org/*" \
  "+https://cdnjs.cloudflare.com/*" "+https://code.jquery.com/*" \
  "+https://fonts.googleapis.com/*" "+https://fonts.gstatic.com/*" "+https://i.imgur.com/*" \
  "-*/publicrepo/*" "-*/chromebook/driverlicense/*" "-*/chromebook/updater/*" "-*/sdks.html" "-*.deb" \
  -K -r9999 -%e0 -c4 -%c2 -A400000 -T30 -R3 -s2 \
  -F "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

python3 mirror/localize.py --raw ~/coolstar-offline/httrack --out ~/coolstar-offline/site
python3 mirror/verify.py   --site ~/coolstar-offline/site
```

- `-K` conserva los enlaces originales (imprescindible para el post-proceso).
- `-%e0` no rastrea sitios ajenos, pero sí baja sus recursos si el filtro `+` lo permite.
- `-A400000` limita a 400 kB/s, `-%c2` a 2 conexiones/s, `-c4` a 4 sockets.
- `-s2` respeta robots.txt.
- **Reanudar**: añade `-i` (continúa el espejado usando la caché `hts-cache/`).
- En Windows, WinHTTrack tiene las mismas opciones en pestañas *Limits*, *Scan rules*,
  *Spider* y *Build*; el equivalente de `-K` está en *Build → keep original links*.

**Cuándo elegir HTTrack:** si prefieres interfaz gráfica o si wget se atasca con
Cloudflare. **Cuándo no:** su reescritura de enlaces es menos predecible con query
strings y nombres con `%20`.

---

## 6. Abrir y comprobar la copia

### 6.1 Servidor local (recomendado)

```bash
python3 mirror/serve.py --site ~/coolstar-offline/site --port 8000
# o el equivalente estándar, desde dentro de la carpeta site/:
python3 -m http.server 8000
```
```powershell
py mirror\serve.py --site D:\coolstar-offline\site --port 8000
```
Abre **http://localhost:8000/**. Con `serve.py` se añaden los MIME correctos de
`.webp` y `.woff2`, que algunos Python antiguos no traen.

### 6.2 Apertura directa (`file://`)

Funciona para casi todo (todas las rutas son relativas), pero **usa el servidor
local** si vas a consultar la guía de instalación por modelo: las URL
`windows-install.html?device=XXXX` y algunos comportamientos de JS son más fiables
sirviéndose por HTTP que con `file://`.

### 6.3 Lista de comprobación

1. `python3 mirror/verify.py --site …/site` → `enlaces_locales_rotos: 0` y
   `recursos_externos_pendientes: 0`.
2. Portada y `/iOS.html`: imágenes y logos visibles.
3. `/chromebook/`: **fondo de pantalla visible** (es la prueba de que el CSS en línea
   se resolvió) y tarjetas con estilo Materialize.
4. `/chromebook/windows-install.html`: los iconos salen como **iconos**, no como las
   palabras `menu` / `info` / `developer_mode` (prueba de Material Icons).
5. `/chromebook/windows.html`: la tabla de dispositivos se rellena y, al pulsar un
   modelo, la guía carga ese modelo (prueba de la query string).
6. `/electra/` y `/electra1112/`: cabeceras de imgur visibles.
7. `_sites/chimera.coolstar.org/index.html`: imagen principal y avatares.
8. Un `.exe`/`.zip` de `chromebook/downloads/` existe y pesa lo mismo que el original.
9. Con el Wi-Fi apagado, recarga varias páginas: nada debe quedar en blanco.

---

## 7. Limitaciones de este sitio y qué hacer

| Limitación | Qué pasa en la copia | Qué hacer |
|---|---|---|
| **Gestor de licencias** `/chromebook/driverlicense/` | Excluido: login, registro y Patreon necesitan servidor. El enlace sigue apuntando al sitio real. | Ábrelo online cuando lo necesites. No intentes archivarlo con credenciales. |
| **Endpoint PHP** `/chromebook/updater/updater.php` | No se descarga (excluido). | Nada que hacer: sólo lo usa la herramienta de firmware, no la navegación. |
| **Repositorio APT** `/publicrepo/` | Sólo se guarda la portada; los `.deb` se excluyen a propósito (podrían ser decenas de miles de ficheros). | Si quieres los paquetes, es una tarea aparte y explícita, no un espejado web. |
| **`/sdks.html`** | No se descarga: `robots.txt` lo prohíbe. | Respétalo. Sólo con permiso explícito del autor: `--ignore-robots`. |
| **Páginas excluidas** (robots, licencias, APT) | Su enlace se reescribe a la **URL absoluta del sitio real**, no a una ruta local rota. Quedan listadas en `informe-localizacion.json` → `enlaces_excluidos_que_apuntan_al_sitio_real`. | Ábrelas online si las necesitas. |
| **Descargas alojadas fuera** (GitHub `.ipa`, Mega, Windows Update, drivers de Intel/AMD/Realtek) | Los enlaces siguen siendo externos; no se descargan los binarios ajenos. | Descárgalos aparte si los necesitas. Están listados en `informe-verificacion.json`. |
| **Widget de Patreon** en `/electra/` | El `iframe` queda vacío. | Es contenido de terceros en vivo; no es archivable. |
| **Foro, Discord, tienda** (`forum.chrultrabook.com`, `discord.gg`, `shop.fyralabs.com`) | Enlaces externos normales. | Requieren conexión. |
| **Otros proyectos** (`taurine.app`, `theodyssey.dev`, `getsileo.app`) | Son sitios distintos, no subdominios: fuera del alcance por defecto. | Para incluirlos: añade el host a `site_subdomains` en `mirror/config.json` y su URL a `mirror/seeds.txt`, y relanza. |
| **Búsqueda / formularios** | No hay buscador propio en el sitio; si aparece alguno, no funcionará sin servidor. | Usa la búsqueda del navegador o `grep -r` sobre `site/`. |
| **Contenido que cambie** | La copia es una foto del día en que se hizo. | Relanza el mismo comando: wget reanuda y actualiza. |
| **Páginas huérfanas** | Si una página no está enlazada desde ninguna otra, el rastreo no la ve. | Añádela a `mirror/seeds.txt` y relanza. |
| **Cloudflare** | Si sirve un desafío JS a wget, la fase 1 devolverá 403. | Exporta cookies del navegador (extensión "Get cookies.txt") y usa `--cookies ruta/cookies.txt`; o prueba HTTrack. |

---

## 8. Uso responsable

Rastreo con 1 s de espera media, 400 kB/s de techo y respeto de `robots.txt`
(sólo prohíbe `/sdks.html`); la descarga extra se limita a los recursos que las
páginas ya descargadas necesitan para verse. Es una copia para **uso personal y
offline**: el contenido sigue siendo de su autor, no lo republiques ni lo
redistribuyas sin permiso.

---

## 9. Pruebas del kit

```bash
python3 mirror/tests/run_tests.py
```
**20 tests** sobre un fixture que replica la estructura real (hosts mezclados, CSS en
línea, CDN, Google Fonts → gstatic, Cloudflare, `?device=`, `srcset`, subdominio,
binarios con espacios, `robots.txt`, repositorio APT y zona con login). Cubren los dos
motores de rastreo y el orquestador completo (`--engine python`). No salen a Internet:
levantan un servidor HTTP local que hace de sitio original.

---

## 10. Resolución de problemas

### `Failed when searching source: msstore` / `0x8a15003b : Rest API internal error`

El origen `msstore` de winget está fallando. **No es un problema de tu equipo.**
Fija el origen bueno:

```powershell
winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
winget install --id JernejSimoncic.Wget -e --source winget --accept-package-agreements --accept-source-agreements
```

Si sigue molestando: `winget source remove --name msstore` (para restaurarlo después,
`winget source reset --force`). Y si `winget` no existe en tu sistema, instala Python
desde python.org marcando *Add python.exe to PATH*: el kit no necesita winget.

### `No se encuentra 'wget'`

Ya no es un bloqueo: el kit sigue con su motor de Python. Si quieres forzarlo:

```powershell
py .\mirror\mirror.py --engine python --workdir D:\coolstar-offline
```

Si acabas de instalar wget y no lo detecta, cierra y reabre la terminal (o usa
`mirror.ps1`, que refresca el `PATH` solo). También puedes indicar la ruta exacta:

```powershell
py .\mirror\mirror.py --engine wget --wget "$env:LOCALAPPDATA\Microsoft\WinGet\Links\wget.exe" --workdir D:\coolstar-offline
```

### `python` abre Microsoft Store en vez de ejecutar

Es el alias de ejecución de aplicaciones de Windows. Instala Python de verdad
(comando de arriba) o usa el lanzador `py`. `mirror.ps1` comprueba que el intérprete
responde `Python 3` antes de usarlo, para no caer en ese alias.

### `winget` no se reconoce como comando

Instala *App Installer* desde Microsoft Store, o sáltate winget: Python desde
python.org es suficiente.

### La fase 1 devuelve 403 o páginas "Just a moment…"

Cloudflare está desafiando al cliente. Exporta las cookies del navegador con una
extensión tipo "Get cookies.txt" y usa `--cookies ruta\cookies.txt` (motor wget), o
prueba HTTrack (§5).

### Quiero empezar de cero

Borra `coolstar-offline/raw` y `coolstar-offline/site`. Los informes y
`mapa-recursos.json` se regeneran solos.
