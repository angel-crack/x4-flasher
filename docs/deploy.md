# Desplegar eink.negentropix.app

eink corre en el mismo EC2 que Negentropix y MyLife, como proyecto de Docker aparte en `/home/deploy/eink`.

```
Cloudflare DNS  eink.negentropix.app  A  77.112.136.174  (DNS only)
        │
negentropix-web-1 (Caddy) ── eink.negentropix.app ──► eink-app:8000  (API + web)
        │                                                  │
        └── red negentropix_default ─────────────► negentropix-mongo-1 (db "eink")
```

## Puesta en marcha (una sola vez)

1. **DNS (Cloudflare):** registro `A` `eink` → `77.112.136.174`, **DNS only** (nube gris), igual que `life`.
2. **Auth0** (tenant `dev-xc2ob42ujd1uxovv.us.auth0.com`):
   - *APIs → Create API*: nombre `eink API`, identifier `https://eink.negentropix.app`, RS256, *Allow Offline Access* activado.
   - *Applications → Create Application*: `eink Web`, tipo **Single Page Application**. En *Settings*:
     - Allowed Callback URLs, Allowed Logout URLs y Allowed Web Origins: `https://eink.negentropix.app/` (y `http://localhost:5173/` para desarrollo).
     - *Refresh Token Rotation*: activado.
   - Copia su **Client ID** (no es secreto).
   - *Applications → Create Application*: `eink Connections`, tipo **Regular Web Application** (sirve solo para conectar Negentropix y MyLife; el inicio de sesión sigue siendo `eink Web`). En *Settings*:
     - Allowed Callback URLs: `https://eink.negentropix.app/api/connections/callback` (y `http://localhost:5173/api/connections/callback`).
     - *Advanced → Grant Types*: Authorization Code y Refresh Token. *Refresh Token Rotation*: activado.
     - *Connections*: las mismas que Negentropix (passkeys / passwordless).
   - En *Negentropix API* (`https://api.negentropix.app`) y *MyLife API* (`https://life.negentropix.app`): *Allow Offline Access* activado, y autoriza `eink Connections` para acceso de usuario (*Application Access → User Access: Authorized*).
   - Copia el **Client ID** y el **Client Secret** de `eink Connections` (el secret, desde el portapapeles; nunca en el chat).
3. **GitHub** (`angel-crack/x4-flasher`):
   - *Settings → Environments → New environment* `production`, con los secrets `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` y `DEPLOY_HOST` (los mismos que en Negentropix y MyLife).
   - *Settings → Secrets and variables → Actions → Variables*: `DEPLOY_ENABLED` = `true`.
4. **Carpeta en el servidor:**
   ```bash
   ssh -i ~/.ssh/negentropix_deploy deploy@77.112.136.174 'mkdir -p ~/eink/backups && chmod 700 ~/eink'
   scp -i ~/.ssh/negentropix_deploy infra/prod/{docker-compose.yml,deploy.sh,backup.sh,create-db-user.sh} deploy@77.112.136.174:/home/deploy/eink/
   ssh -i ~/.ssh/negentropix_deploy deploy@77.112.136.174 'cd ~/eink && chmod +x *.sh && ./create-db-user.sh'
   ```
5. **Resto del `.env`** en `/home/deploy/eink/.env` (ver `infra/prod/.env.example`): `AUTH0_DOMAIN`, `AUTH0_AUDIENCE`, `AUTH0_CLIENT_ID`, `AUTH0_CONNECT_CLIENT_ID`, `AUTH0_CONNECT_CLIENT_SECRET`, `ALLOWED_EMAILS`. `create-db-user.sh` ya escribe `MONGO_URI` y `TOKEN_KEY`.
6. **Caddy:** añade `infra/prod/Caddyfile.snippet` al `infra/prod/Caddyfile` **del repo de Negentropix** y haz push (su CI copia el Caddyfile). Luego:
   `docker exec negentropix-web-1 caddy reload --config /etc/caddy/Caddyfile`
7. **Primer deploy:** *Actions → Build & deploy → Run workflow* (o cualquier push a `main`).
8. **Backups:** cron del usuario `deploy`:
   `45 3 * * * /home/deploy/eink/backup.sh >> /home/deploy/eink/backups/backup.log 2>&1`

## Comprobar

```bash
curl -s https://eink.negentropix.app/api/health      # {"ok":true}
ssh -i ~/.ssh/negentropix_deploy deploy@77.112.136.174 'cd ~/eink && cat .deployed-tag && docker compose logs --since 5m eink-app | grep "Started ("'
```

**Volver atrás:** `IMAGE_TAG=<sha anterior> ./deploy.sh` en `/home/deploy/eink`.

## Desarrollo en local

```bash
# API (necesita MongoDB, por ejemplo en el puerto 27018)
cd backend && python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
AUTH_MODE=dev ALLOWED_EMAILS=tu@email DEV_USER_EMAIL=tu@email ALLOW_PRIVATE_TARGETS=true \
  MONGO_URI="mongodb://localhost:27018/?directConnection=true" .venv/bin/uvicorn app.main:app --reload --port 8000
# (ALLOW_PRIVATE_TARGETS deja probar conexiones a http://localhost; en producción solo https públicos)
# Tests
TEST_MONGO_URI="mongodb://localhost:27018/?directConnection=true" .venv/bin/python -m pytest -q
# Web (en otra terminal, en la raíz): /api va al puerto 8000
npm run dev
```

## API para el lector

| Llamada | Quién | Qué hace |
|---|---|---|
| `POST /api/device/pair` `{model, firmware}` | lector | Devuelve `{pairingId, code, pollSecret, expiresIn, pollSeconds}`. El lector muestra `code`. |
| `GET /api/device/pair/{pairingId}` + `X-Pair-Secret` | lector | `{status:"pending"}` hasta que alguien escribe el código en la web; luego, **una sola vez**, `{status:"paired", deviceId, token}`. |
| `GET /api/device/feed` + `Authorization: Bearer <token>` (opcional `X-Firmware`, `X-Battery`) | lector | Feed v1: `{v, serverTime, refreshMinutes, device, screens:[{type, title, lines[]}]}` |
| `GET /api/device/sleep-image` + token (opcional `?battery=`, `If-None-Match`) | lector | Imagen de reposo de 1 bit (`backend/app/sleep.py`); `X-Refresh-Seconds` dice cuándo volver (el intervalo elegido, o antes si empieza o termina una reunión). |
| `GET /api/devices/{id}/sleep-design`, `POST …/sleep-draft` `{widgets}` | web (Auth0) | Diseñador del reposo: diseño guardado, catálogo y plantillas; y cada widget dibujado con datos reales sin guardar (`backend/app/widgets.py`). El diseño se guarda en `settings.sleep.layout`. |
| `GET, POST /api/designs`, `PATCH, DELETE /api/designs/{id}` | web (Auth0) | Biblioteca de diseños de reposo, con nombre y categoría (colección `sleepDesigns`, máx. 40). Editar uno en uso actualiza los lectores que lo usan; uno en uso no se borra (409). `rotation` (0, 90, 180, 270) = grados que se gira el lector a la derecha para leerlo; la imagen que recibe es siempre de 480×800. |
| `POST /api/devices/{id}/sleep-use` `{designId}`, `POST …/sleep-gallery` | web (Auth0) | Poner un diseño en el lector (`null` = pantalla automática) y las miniaturas con datos de hoy. |
| `POST /api/devices/{id}/page-preview` `{screen, page, total}` | web (Auth0) | Una página de «Pantallas eink» sin guardar, dibujada como la pinta el lector (`backend/app/pages.py`). Todo se dibuja con Ubuntu, la letra del lector (`backend/app/fonts/`); los emojis se quitan. |
| `GET /api/reading/books` | web (Auth0) | Sección Libros: hoy, minutos por día (30 días) y avance, ritmo y tiempo restante de cada libro, sacados de `readingSessions`. |
| `GET, POST /api/library`, `PATCH, DELETE /api/library/{id}`, `GET …/{id}/file` | web (Auth0) | Biblioteca de EPUB. El archivo va en GridFS (bucket `books`, dentro de la base `eink`, así que entra en su backup). Topes: `LIBRARY_MAX_MB` (500 por persona) y `BOOK_MAX_MB` (50). `doc` es el identificador que usa el lector y une cada libro con sus sesiones de lectura. |
| `POST /api/library/access`, `DELETE /api/library/access/code` | web (Auth0) | Código del catálogo del lector: se muestra una vez y se guarda solo su hash. |
| `GET /opds…` + HTTP Basic (usuario cualquiera, contraseña = código) | lector | La biblioteca como catálogo OPDS 1.2, solo lectura. Al terminar una descarga, el libro sale de «Para el lector». |
| `GET /api/devices/{id}/sleep-shown` | web (Auth0) | La última imagen de reposo entregada al lector, tal como la tiene en pantalla. |
| `GET/PATCH/DELETE /api/devices…`, `POST /api/devices/claim` | web (Auth0) | Gestionar lectores y sus pantallas. |
| `GET /api/apps`, `PUT /api/apps/{key}` `{on}` | web (Auth0) | Las apps de Negentropix Systems: vienen apagadas. Apagar conserva el permiso, pero no se lee nada de ella. |
| `GET /api/apps/{key}/catalog`, `POST …/catalog/{id}/preview`, `POST …/catalog/{id}/save` | web (Auth0) | Qué datos ofrece cada app ([catalog.md](catalog.md)), una muestra y guardarlo como dato. |
| `/api/connections…`, `/api/sources…` | web (Auth0) | APIs de terceros con clave opcional, y datos guardados (ruta + selección JSON, o un conjunto del catálogo con sus campos; caché y tamaño máximo). |
| `POST /api/sources/compute`, `POST /api/sources/derived`, `PUT /api/sources/derived/{id}` | web (Auth0) | Datos calculados: `{source, steps}` con pasos `filter`, `calc`, `group`, `sort`, `limit` y `join` (`backend/app/compute.py`). No se guarda el resultado: se calcula con los datos de cada momento. |
| `GET /api/sources/{id}/fields`, `POST /api/sources/{id}/picture` | web (Auth0) | Qué campos tiene un dato, y ese dato dibujado como lo hará el lector (`backend/app/charts.py`). |

Una pantalla `{"type": "data", "sourceId": "src_…", "title"?}` muestra un dato: en el feed llega con `lines` (texto listo para dibujar) y además `data` (el JSON) o `error`. Cada dato se guarda en caché según su *Refrescar cada*, así el lector puede preguntar seguido sin cargar tus apps.

## Conexiones

- **Negentropix / MyLife:** *Lectores → Conexiones → Añadir → Negentropix* y luego **Conectar**. Auth0 te pide entrar; el servidor guarda el refresh token cifrado (`TOKEN_KEY`) y lo renueva solo (con rotación), así las llamadas van con tu usuario aunque no tengas la web abierta. La vuelta de Auth0 solo se acepta en el mismo navegador que pulsó Conectar.
- **Otra API:** URL base `https://…` y, si hace falta, una cabecera con clave (se guarda cifrada y no se vuelve a mostrar).
- En producción solo se llama a hosts `https` públicos (nunca a la red interna del servidor).
