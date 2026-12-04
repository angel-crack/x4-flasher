# X4 Flasher

Web app para instalar y gestionar el firmware de un **Xteink X4 Pro** (ESP32-S3) desde el navegador, por USB, sin instalar nada. Funciona en **Chrome o Edge** de escritorio (Web Serial).

Hecha con **React + Vite + Fluent UI 9**.

## Estructura

| Ruta | Qué es |
|---|---|
| `src/lib/esp.js` | Lógica de la flash: particiones, otadata, validar imágenes, instalar, respaldar |
| `src/useFlasher.js` | Estado y acciones (conectar, instalar, respaldos, monitor) |
| `src/components/` | Tarjetas de la interfaz (Fluent UI) |
| `src/App.jsx` | Página principal |
| `public/firmware/` | Catálogo de "Mis builds" (`.bin` + `manifest.json`) |
| `scripts/make_manifest.py` | Genera `manifest.json` leyendo cada `.bin` |
| `.github/workflows/deploy.yml` | Compila tu firmware (opcional), compila la web y la publica en Pages |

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

## Publicarlo en GitHub Pages

1. Sube esta carpeta a un repositorio de GitHub (por ejemplo `x4-flasher`). En cuentas gratuitas, Pages necesita que el repo sea **público**.
2. En el repo: **Settings → Pages → Source: GitHub Actions**.
3. Haz push a `main`. El workflow `Build & deploy` publica la web en `https://<usuario>.github.io/x4-flasher/`.

## Que compile tu firmware automáticamente

En **Settings → Secrets and variables → Actions → Variables** del repo del flasher:

| Variable | Ejemplo | Para qué |
|---|---|---|
| `FIRMWARE_REPO` | `tu-usuario/crossink` | Tu fork del firmware. Si está vacía, no se compila nada. |
| `FIRMWARE_ENV` | `x4-pro` | Entorno de PlatformIO (por defecto `x4-pro`). |
| `FIRMWARE_NAME` | `CrossInk de Angel` | Nombre que se ve en “Mis builds”. |

Si el fork es privado, añade el secret `FIRMWARE_TOKEN` (token fine-grained con permiso de solo lectura sobre *Contents* de ese repo).

Para recompilar: **Actions → Build & deploy → Run workflow** (puedes indicar una rama, tag o commit). También acepta `repository_dispatch` con tipo `firmware-updated`, para dispararlo desde el workflow de tu fork en cada push.

Cualquier `.bin` que pongas en `public/firmware/` también aparece en el catálogo; `scripts/make_manifest.py` genera `public/firmware/manifest.json` leyendo la descripción embebida en cada imagen. Un `public/firmware/<archivo>.json` opcional puede fijar `name`, `version` y `notes`.

## Probarlo en local

```bash
npm install
python3 scripts/make_manifest.py public/firmware
npm run dev
# abre http://localhost:5173 en Chrome
```

`npm run build` genera la web final en `dist/`.

Web Serial solo funciona en `https://` o `localhost`.

## Avisos

- Haz un **respaldo** antes de probar builds nuevos. El volcado completo de 16 MB tarda unos 25 minutos.
- Si tu firmware no llama a `esp_ota_mark_app_valid_cancel_rollback()`, el bootloader lo deja en “pendiente de verificar” y puede volver al anterior en el siguiente reinicio. CrossInk ya lo gestiona; tenlo en cuenta en tus cambios.
- Xteink vende varias revisiones de hardware del X4 Pro. Instala solo firmware que soporte tu revisión.

## Créditos

El flujo de flasheo OTA está portado de [crosspoint-tools](https://github.com/crosspoint-reader/crosspoint-tools) (MIT), que es lo que usa crosspointreader.com/install. La comunicación con el chip usa [esptool-js](https://github.com/espressif/esptool-js) (Apache-2.0).
