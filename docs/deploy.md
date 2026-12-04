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
3. **GitHub** (`angel-crack/x4-flasher`):
   - *Settings → Environments → New environment* `production`, con los secrets `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` y `DEPLOY_HOST` (los mismos que en Negentropix y MyLife).
   - *Settings → Secrets and variables → Actions → Variables*: `DEPLOY_ENABLED` = `true`.
4. **Carpeta en el servidor:**
   ```bash
   ssh -i ~/.ssh/negentropix_deploy deploy@77.112.136.174 'mkdir -p ~/eink/backups && chmod 700 ~/eink'
   scp -i ~/.ssh/negentropix_deploy infra/prod/{docker-compose.yml,deploy.sh,backup.sh,create-db-user.sh} deploy@77.112.136.174:/home/deploy/eink/
   ssh -i ~/.ssh/negentropix_deploy deploy@77.112.136.174 'cd ~/eink && chmod +x *.sh && ./create-db-user.sh'
   ```
5. **Resto del `.env`** en `/home/deploy/eink/.env` (ver `infra/prod/.env.example`): `AUTH0_DOMAIN`, `AUTH0_AUDIENCE`, `AUTH0_CLIENT_ID`, `ALLOWED_EMAILS`.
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
AUTH_MODE=dev ALLOWED_EMAILS=tu@email DEV_USER_EMAIL=tu@email \
  MONGO_URI="mongodb://localhost:27018/?directConnection=true" .venv/bin/uvicorn app.main:app --reload --port 8000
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
| `GET/PATCH/DELETE /api/devices…`, `POST /api/devices/claim` | web (Auth0) | Gestionar lectores y sus pantallas. |
