# Catálogo de datos de las apps

Cada app de Negentropix Systems dice qué datos puede dar. eink lo lee y lo muestra en
**Lectores → Conexiones → Catálogo de datos**, sin conocer la app por dentro.

| App | Catálogo | Código |
|---|---|---|
| Negentropix | `https://negentropix.app/api/catalog` | `backend/app/routers/catalog.py` |
| Dawn | `https://life.negentropix.app/v1/catalog` | `backend/app/routers/catalog.py` |
| Rally (sin publicar) | `https://rally.negentropix.app/api/catalog` | `backend/app/routers/catalog.py` |

Las dos rutas piden la sesión de la persona (Bearer de Auth0) y solo devuelven lo que esa
persona ya puede ver.

## `GET <catálogo>`

```json
{
  "v": 1,
  "app": { "id": "mylife", "name": "Dawn", "description": "Tu dinero, tus hábitos y tu lectura." },
  "datasets": [{
    "id": "spending-categories", "name": "Gastos por categoría", "group": "Dinero",
    "description": "En qué se ha ido el dinero en el periodo actual, de mayor a menor.",
    "shape": "list", "path": "/v1/catalog/spending-categories",
    "fields": [{ "key": "amount", "label": "Gastado", "type": "money", "description": "" }],
    "params": [{ "key": "limit", "label": "Cuántos", "type": "number", "default": 10, "min": 1, "max": 50 }]
  }]
}
```

- `id`: minúsculas, números y guiones. No cambiarlo: los datos guardados lo recuerdan.
- `fields`: primero los importantes (eink marca los 4 primeros). Tipos: `text`, `number`, `money`
  (en unidades, no centavos), `percent` (0–100), `minutes`, `date`, `datetime`, `boolean`.
- `params`: `number` (con `min` y `max`) o `choice` (con `options: [{value, label}]`).

## `GET <path>?<params>&tz=America/Bogota`

`{"items": [{…}]}` si `shape` es `list`; `{"item": {…}}` si es `record`. Cada registro trae justo
los campos anunciados (hay una prueba de eso en cada app), con `null` cuando no hay valor.

Nunca van en un catálogo: contraseñas, chat, enlaces de reunión, notas ni textos internos de los
tickets, mensajes del banco ni números de tarjeta o cuenta.

## Añadir una app

1. En la app, un `routers/catalog.py` como los de arriba.
2. En eink, una entrada en `backend/app/apps.py`. Con `"soon": True` sale como «Próximamente».
3. En Auth0, activar *Allow Offline Access* en su API y autorizar `eink Connections`.

Para probar con las apps en local: `APP_URLS='{"mylife":"http://localhost:8012"}'` y
`ALLOW_PRIVATE_TARGETS=true`.
