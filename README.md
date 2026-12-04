# eink · X4 Flasher

Web y API de **eink.negentropix.app**: flashea tu Xteink X4 Pro desde el navegador y gestiona los lectores y lo que muestran: conecta Negentropix, MyLife u otras APIs, elige datos y ponlos en pantallas. Despliegue y API del lector: [docs/deploy.md](docs/deploy.md).

Web app para instalar y gestionar el firmware de un **Xteink X4 Pro** (ESP32-S3) desde el navegador, por USB, sin instalar nada. Funciona en **Chrome o Edge** de escritorio (Web Serial).

Hecha con **React + Vite + Fluent UI 9** (web) y **FastAPI + MongoDB** (`backend/`), en una sola imagen Docker.

## Estructura

| Ruta | Qué es |
|---|---|
| `src/lib/esp.js` | Lógica de la flash: particiones, otadata, validar imágenes, instalar, respaldar |
| `src/useFlasher.js` | Estado y acciones (conectar, instalar, respaldos, monitor) |
| `src/components/` | Tarjetas de la interfaz (Fluent UI) |
| `src/App.jsx` | Página principal |
| `public/firmware/` | Catálogo de "Mis builds" (`.bin` + `manifest.json`) |
| `scripts/make_manifest.py` | Genera `manifest.json` leyendo cada `.bin` |
| `backend/` | API: login Auth0, lectores, emparejamiento y feed |
| `infra/prod/` | Docker Compose, deploy y backups en el EC2 |
| `.github/workflows/deploy.yml` | Tests, compila tu firmware (opcional), imagen ARM64 y deploy al EC2 |

## Qué hace

- **Conectar** y ver el chip, MAC, tamaño de flash y la tabla de particiones.
- **Ver qué firmware hay en cada slot** (app0 / app1), cuál está en uso, y reconocer tus builds por MD5.
- **Instalar firmware** desde el catálogo (“Mis builds”), un `.bin` local o una URL.
  - Se escribe en el slot que *no* está en uso y luego se cambia `otadata` en estado *NEW*. Si el firmware nuevo no arranca, el bootloader del X4 Pro vuelve solo al anterior.
  - Nunca toca el bootloader, la tabla de particiones ni NVS (ajustes).
  - Valida la imagen antes de escribir (byte mágico, segmentos, checksum, SHA-256, chip ESP32-S3, que sea la app y no el bootloader, que quepa en el slot).
- **Volver al firmware anterior** con un clic (cambia el slot de arranque sin escribir firmware).
- **Respaldos**: el firmware activo como `.bin` reinstalable, o un volcado completo de 16 MB.
- **Restaurar** un volcado completo (con confirmación escrita).
- **Monitor serie** para ver los logs de tu firmware.
- **Lectores** (en eink.negentropix.app): emparejar el X4, conectar Negentropix y MyLife con un clic y elegir sus pantallas.
  Hay pantallas listas que el servidor arma con tus datos y deja en pocas líneas (`backend/app/presets.py`):
  Negentropix → Agenda, Tickets abiertos, Mis tareas; MyLife → Saldos, Gastos del mes, Últimos movimientos, Deudas.
  Se guardan 5 minutos por persona y opciones, así los lectores pueden preguntar seguido sin cargar las apps.
  “Probar con un lector simulado” deja verlas sin el aparato.

## Publicarlo

Ver [docs/deploy.md](docs/deploy.md). Cada push a `main` corre los tests, construye la imagen y la despliega en el servidor.

## Que compile tu firmware automáticamente

En **Settings → Secrets and variables → Actions → Variables** de este repo:

| Variable | Ejemplo | Para qué |
|---|---|---|
| `FIRMWARE_REPO` | `tu-usuario/crossink` | Tu fork del firmware. Si está vacía, no se compila nada. |
| `FIRMWARE_ENV` | `x4-pro` | Entorno de PlatformIO (por defecto `x4-pro`). |
| `FIRMWARE_NAME` | `CrossInk de Angel` | Nombre que se ve en “Mis builds”. |

Si el fork es privado, añade el secret `FIRMWARE_TOKEN` (token fine-grained con permiso de solo lectura sobre *Contents* de ese repo).

Para recompilar: **Actions → Build & deploy → Run workflow** (puedes indicar una rama, tag o commit). También acepta `repository_dispatch` con tipo `firmware-updated`, para dispararlo desde el workflow de tu fork en cada push.

Cualquier `.bin` que pongas en `public/firmware/` también aparece en el catálogo; `scripts/make_manifest.py` genera `public/firmware/manifest.json` leyendo la descripción embebida en cada imagen. Un `public/firmware/<archivo>.json` opcional puede fijar `name`, `version` y `notes`.

## Probarlo en local

Ver la sección *Desarrollo en local* de [docs/deploy.md](docs/deploy.md). Web Serial solo funciona en `https://` o `localhost`.

## Avisos

- Haz un **respaldo** antes de probar builds nuevos. El volcado completo de 16 MB tarda unos 25 minutos.
- Si tu firmware no llama a `esp_ota_mark_app_valid_cancel_rollback()`, el bootloader lo deja en “pendiente de verificar” y puede volver al anterior en el siguiente reinicio. CrossInk ya lo gestiona; tenlo en cuenta en tus cambios.
- Xteink vende varias revisiones de hardware del X4 Pro. Instala solo firmware que soporte tu revisión.

## Créditos

El flujo de flasheo OTA está portado de [crosspoint-tools](https://github.com/crosspoint-reader/crosspoint-tools) (MIT), que es lo que usa crosspointreader.com/install. La comunicación con el chip usa [esptool-js](https://github.com/espressif/esptool-js) (Apache-2.0).
