import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge, Button, Text, Tooltip, makeStyles, tokens,
} from '@fluentui/react-components';
import {
  Add20Regular, DataUsage24Regular, Delete20Regular, Edit20Regular, Eye20Regular, PlugConnected20Regular,
  PlugConnected24Regular, PlugDisconnected20Regular,
} from '@fluentui/react-icons';
import Section from './Section.jsx';
import FormDialog from './FormDialog.jsx';

/**
 * The person's other apps (connections) and the data items read from them.
 * A reader shows a data item through a screen of type "Un dato de tus conexiones".
 */

// Your own apps: shown as ready-made tiles with a single "Conectar".
// testPath is a cheap call made right after connecting to show it works.
const BUILT_IN = [
  {
    key: 'negentropix', name: 'Negentropix', kind: 'auth0', baseUrl: 'https://negentropix.app', audience: 'https://api.negentropix.app',
    description: 'Tickets, tareas, agenda y proyectos.', testPath: '/api/me',
  },
  {
    key: 'mylife', name: 'MyLife', kind: 'auth0', baseUrl: 'https://life.negentropix.app', audience: 'https://life.negentropix.app',
    description: 'Gastos, cuentas y deudas.', testPath: '/v1/wallets',
  },
];
const OTHER_API = { name: '', kind: 'http', baseUrl: 'https://', audience: '', headerName: '' };
const builtInFor = (c) => BUILT_IN.find((b) => c.kind === 'auth0' && c.audience === b.audience);

function summarize(data) {
  if (Array.isArray(data)) return `${data.length} elemento${data.length === 1 ? '' : 's'}`;
  if (data && typeof data === 'object') {
    const name = data.email || data.name || data.displayName;
    return name ? String(name) : `${Object.keys(data).length} campos`;
  }
  return String(data).slice(0, 60);
}

export const useConnStyles = makeStyles({
  list: { display: 'flex', flexDirection: 'column', gap: '8px' },
  row: {
    display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap', padding: '10px 12px',
    borderRadius: tokens.borderRadiusMedium, border: `1px solid ${tokens.colorNeutralStroke2}`,
  },
  rowMain: { flex: 1, minWidth: '200px', display: 'flex', flexDirection: 'column', gap: '2px' },
  muted: { color: tokens.colorNeutralForeground3 },
  mono: { fontFamily: tokens.fontFamilyMonospace, fontSize: '12px', wordBreak: 'break-all' },
  actions: { display: 'flex', gap: '4px', flexWrap: 'wrap' },
  tiles: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '8px' },
  tile: {
    display: 'flex', alignItems: 'center', gap: '12px', padding: '14px', borderRadius: tokens.borderRadiusLarge,
    border: `1px dashed ${tokens.colorBrandStroke1}`, backgroundColor: tokens.colorNeutralBackground1,
  },
  bar: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' },
  pre: {
    margin: 0, padding: '12px', maxHeight: '50vh', overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all',
    backgroundColor: '#111', color: '#d6d6d6', borderRadius: tokens.borderRadiusLarge,
    fontFamily: tokens.fontFamilyMonospace, fontSize: '12px',
  },
});

// --- Connections ----------------------------------------------------------------

export function Connections({ api, connections, sources, reload, ask, setNotice, connectEnabled, justConnected }) {
  const s = useConnStyles();
  const [edit, setEdit] = useState(null); // {initial, id?}
  const [test, setTest] = useState(null); // connection
  const [busy, setBusy] = useState(null); // built-in key being connected
  const checked = useRef(false);

  // Back from Auth0: say which app is connected and prove it with a quick call.
  useEffect(() => {
    if (!justConnected || checked.current) return;
    const c = connections.find((x) => x.id === justConnected);
    if (!c) return;
    checked.current = true;
    const path = builtInFor(c)?.testPath;
    if (!path) { setNotice({ intent: 'success', text: `${c.name} conectada ✓` }); return; }
    setNotice({ intent: 'success', text: `${c.name} conectada. Comprobando…` });
    api(`connections/${c.id}/test`, { method: 'POST', body: { path } })
      .then((r) => setNotice(r.ok
        ? { intent: 'success', text: `${c.name} conectada ✓ — responde bien (${summarize(r.data)}).` }
        : { intent: 'warning', text: `${c.name} conectada, pero la prueba falló: ${r.error || `HTTP ${r.status}`}` }))
      .catch((err) => setNotice({ intent: 'warning', text: `${c.name} conectada, pero la prueba falló: ${err.message}` }));
  }, [justConnected, connections, api, setNotice]);

  const fields = [
    { key: 'name', label: 'Nombre', required: true },
    {
      key: 'kind', label: 'Tipo', type: 'select', options: [
        { value: 'auth0', label: 'App con tu cuenta (Auth0: Negentropix, MyLife)' },
        { value: 'http', label: 'Otra API HTTPS' },
      ],
    },
    { key: 'baseUrl', label: 'URL base', required: true, placeholder: 'https://…' },
    { key: 'audience', label: 'Identificador de la API en Auth0 (audience)', show: (v) => v.kind === 'auth0', placeholder: 'https://api.negentropix.app' },
    { key: 'headerName', label: 'Cabecera con la clave (opcional)', show: (v) => v.kind === 'http', placeholder: 'X-Api-Key o Authorization' },
    {
      key: 'secret', label: 'Valor de la clave', type: 'password', show: (v) => v.kind === 'http' && v.headerName,
      hint: 'Se guarda cifrada y nunca se vuelve a mostrar. Déjalo vacío para conservar la actual.',
    },
  ];

  const save = async (v) => {
    const body = { name: v.name, kind: v.kind, baseUrl: v.baseUrl, audience: v.audience || '', headerName: v.headerName || '' };
    if (v.secret) body.secret = v.secret;
    if (edit.id) await api(`connections/${edit.id}`, { method: 'PUT', body });
    else await api('connections', { method: 'POST', body });
    await reload();
  };

  const connect = async (c) => {
    try {
      const { url } = await api(`connections/${c.id}/connect`, { method: 'POST' });
      window.location.href = url;
    } catch (err) { setNotice({ intent: 'error', text: err.message }); setBusy(null); }
  };

  // One click: create the connection if it doesn't exist yet, then straight to Auth0.
  const connectBuiltIn = async (b) => {
    setBusy(b.key);
    try {
      const existing = connections.find((c) => builtInFor(c) === b);
      const c = existing || await api('connections', { method: 'POST', body: { name: b.name, kind: b.kind, baseUrl: b.baseUrl, audience: b.audience } });
      await connect(c);
    } catch (err) { setNotice({ intent: 'error', text: err.message }); setBusy(null); }
  };

  const disconnect = async (c) => {
    if (!await ask({ title: `¿Desconectar ${c.name}?`, body: 'Se borra la autorización guardada. Los dispositivos dejarán de recibir sus datos hasta que la conectes otra vez.', actions: [{ label: 'Cancelar', value: false }, { label: 'Desconectar', appearance: 'primary', value: true }] })) return;
    try {
      await api(`connections/${c.id}/disconnect`, { method: 'POST' });
      await reload();
    } catch (err) { setNotice({ intent: 'error', text: err.message }); }
  };

  const remove = async (c) => {
    if (!await ask({ title: `¿Eliminar ${c.name}?`, body: 'No se puede deshacer.', actions: [{ label: 'Cancelar', value: false }, { label: 'Eliminar', appearance: 'primary', value: true }] })) return;
    try {
      await api(`connections/${c.id}`, { method: 'DELETE' });
      await reload();
    } catch (err) { setNotice({ intent: 'error', text: err.message }); }
  };

  const addMenu = (
    <Tooltip content="Cualquier API HTTPS, con clave opcional" relationship="description">
      <Button icon={<Add20Regular />} style={{ whiteSpace: 'nowrap' }} onClick={() => setEdit({ initial: OTHER_API })}>Otra API</Button>
    </Tooltip>
  );
  // Built-in apps not connected yet appear as tiles; connected ones are listed below.
  const pending = connectEnabled ? BUILT_IN.filter((b) => !connections.some((c) => builtInFor(c) === b && c.connected)) : [];
  const listed = connections.filter((c) => !(builtInFor(c) && !c.connected && connectEnabled));

  return (
    <Section icon={<PlugConnected24Regular />} title="Conexiones" action={addMenu}
      description={connectEnabled ? 'Tus apps de donde salen los datos. Negentropix y MyLife se conectan con un clic usando tu cuenta; el servidor mantiene el acceso solo.' : 'Tus apps de donde salen los datos. (Este servidor aún no tiene configurada la conexión con Auth0: por ahora solo APIs con clave.)'}>
      <div className={s.list}>
        {pending.length > 0 && (
          <div className={s.tiles}>
            {pending.map((b) => (
              <div key={b.key} className={s.tile}>
                <div className={s.rowMain}>
                  <Text weight="semibold">{b.name}</Text>
                  <Text size={200} className={s.muted}>{b.description}</Text>
                </div>
                <Button appearance="primary" icon={<PlugConnected20Regular />} disabled={!!busy} onClick={() => connectBuiltIn(b)}>
                  {busy === b.key ? 'Abriendo…' : 'Conectar'}
                </Button>
              </div>
            ))}
          </div>
        )}
        {!listed.length && !pending.length && <Text className={s.muted}>Todavía no hay conexiones.</Text>}
        {listed.map((c) => {
          const used = sources.filter((x) => x.connectionId === c.id).length;
          return (
            <div key={c.id} className={s.row}>
              <div className={s.rowMain}>
                <div className={s.bar}>
                  <Text weight="semibold">{c.name}</Text>
                  {c.kind === 'auth0'
                    ? (c.connected ? <Badge color="success" appearance="tint">Conectada{c.accountEmail ? ` · ${c.accountEmail}` : ''}</Badge> : <Badge color="warning" appearance="tint">Sin autorizar</Badge>)
                    : <Badge appearance="tint" color="informative">API{c.hasSecret ? ' · con clave' : ''}</Badge>}
                </div>
                <Text className={s.mono}>{c.baseUrl}</Text>
                {c.lastError && <Text size={200} style={{ color: tokens.colorPaletteRedForeground1 }}>{c.lastError}</Text>}
                {used > 0 && <Text size={200} className={s.muted}>{used === 1 ? '1 dato la usa' : `${used} datos la usan`}</Text>}
              </div>
              <div className={s.actions}>
                {c.kind === 'auth0' && (c.connected
                  ? <Tooltip content="Olvidar la autorización" relationship="label"><Button icon={<PlugDisconnected20Regular />} appearance="subtle" onClick={() => disconnect(c)} /></Tooltip>
                  : <Button appearance="primary" icon={<PlugConnected20Regular />} disabled={!connectEnabled} onClick={() => connect(c)}>Conectar</Button>)}
                <Button icon={<Eye20Regular />} onClick={() => setTest(c)}>Probar</Button>
                <Tooltip content="Editar" relationship="label"><Button icon={<Edit20Regular />} appearance="subtle" onClick={() => setEdit({ id: c.id, initial: { ...c, secret: '' } })} /></Tooltip>
                <Tooltip content="Eliminar" relationship="label"><Button icon={<Delete20Regular />} appearance="subtle" onClick={() => remove(c)} /></Tooltip>
              </div>
            </div>
          );
        })}
      </div>
      <FormDialog open={!!edit} title={edit?.id ? 'Editar conexión' : 'Nueva conexión'} fields={fields} initial={edit?.initial}
        onSubmit={save} onClose={() => setEdit(null)} />
      <FormDialog open={!!test} title={`Probar ${test?.name || ''}`} submitLabel="Llamar"
        fields={[{ key: 'path', label: 'Ruta', placeholder: '/api/health', hint: `Se llama a ${test?.baseUrl || ''} + ruta, con tu autorización.` }]}
        initial={{ path: '/' }}
        onSubmit={async (v) => {
          const r = await api(`connections/${test.id}/test`, { method: 'POST', body: { path: v.path || '/' } });
          setTimeout(() => showJson(ask, s, r.ok ? `HTTP ${r.status}` : 'Falló', r.ok ? r.data : (r.error || r.data)), 0);
          await reload();
        }}
        onClose={() => setTest(null)} />
    </Section>
  );
}

function showJson(ask, s, title, data) {
  ask({ title, body: <pre className={s.pre}>{typeof data === 'string' ? data : JSON.stringify(data, null, 2)}</pre> });
}

// --- Sources ----------------------------------------------------------------------

export function Sources({ api, connections, sources, devices, reload, ask, setNotice }) {
  const s = useConnStyles();
  const [edit, setEdit] = useState(null);
  const connName = (id) => connections.find((c) => c.id === id)?.name || '¿?';

  const fields = useMemo(() => [
    { key: 'name', label: 'Nombre', required: true, placeholder: 'Mis tickets abiertos' },
    { key: 'connectionId', label: 'Conexión', type: 'select', options: connections.map((c) => ({ value: c.id, label: c.name })), placeholder: 'Elige una' },
    { key: 'path', label: 'Ruta', required: true, placeholder: '/api/…', hint: 'Se pide con GET a la URL base de la conexión + esta ruta.' },
    { key: 'select', label: 'Quedarse solo con (opcional)', placeholder: '/items', hint: 'JSON Pointer: /items, /items/0/title… Útil para que quepa en el lector.' },
    { key: 'refreshSeconds', label: 'Refrescar cada (segundos)', type: 'number', hint: 'Entre 30 y 86400. Mientras tanto el lector recibe la copia guardada.' },
    { key: 'maxBytes', label: 'Tamaño máximo (bytes)', type: 'number', hint: 'El lector tiene poca memoria: por defecto 8192.' },
  ], [connections]);

  const save = async (v) => {
    const body = { name: v.name, connectionId: v.connectionId, path: v.path, select: v.select || '', refreshSeconds: Number(v.refreshSeconds) || 300, maxBytes: Number(v.maxBytes) || 8192 };
    if (edit.id) await api(`sources/${edit.id}`, { method: 'PUT', body });
    else await api('sources', { method: 'POST', body });
    await reload();
  };

  const preview = async (x) => {
    try {
      const r = await api(`sources/${x.id}/preview`, { method: 'POST' });
      showJson(ask, s, `Lo que recibe el lector: ${x.name}`, r.ok ? r.screen : r.error);
    } catch (err) { setNotice({ intent: 'error', text: err.message }); }
  };

  const remove = async (x) => {
    if (!await ask({ title: `¿Eliminar ${x.name}?`, body: 'Los dispositivos que lo usan dejarán de recibirlo.', actions: [{ label: 'Cancelar', value: false }, { label: 'Eliminar', appearance: 'primary', value: true }] })) return;
    try {
      await api(`sources/${x.id}`, { method: 'DELETE' });
      await reload();
    } catch (err) { setNotice({ intent: 'error', text: err.message }); }
  };

  return (
    <Section icon={<DataUsage24Regular />} title="Datos"
      description="Avanzado: llamadas a una API que puedes poner en un diseño o en una página del lector."
      action={<Button icon={<Add20Regular />} disabled={!connections.length} onClick={() => setEdit({ initial: { connectionId: connections[0]?.id, path: '/', refreshSeconds: 300, maxBytes: 8192 } })}>Añadir</Button>}>
      <div className={s.list}>
        {!sources.length && <Text className={s.muted}>{connections.length ? 'Añade el primer dato.' : 'Primero añade una conexión.'}</Text>}
        {sources.map((x) => {
          const users = devices.filter((d) => (d.settings?.screens || []).some((sc) => sc.type === 'data' && sc.sourceId === x.id)).length;
          return (
            <div key={x.id} className={s.row}>
              <div className={s.rowMain}>
                <Text weight="semibold">{x.name}</Text>
                <Text className={s.mono}>{connName(x.connectionId)} · GET {x.path}{x.select ? ` → ${x.select}` : ''}</Text>
                <Text size={200} className={s.muted}>Cada {x.refreshSeconds}s · máx. {x.maxBytes} B · en {users} lector{users === 1 ? '' : 'es'}</Text>
              </div>
              <div className={s.actions}>
                <Button icon={<Eye20Regular />} onClick={() => preview(x)}>Vista previa</Button>
                <Tooltip content="Editar" relationship="label"><Button icon={<Edit20Regular />} appearance="subtle" onClick={() => setEdit({ id: x.id, initial: x })} /></Tooltip>
                <Tooltip content="Eliminar" relationship="label"><Button icon={<Delete20Regular />} appearance="subtle" onClick={() => remove(x)} /></Tooltip>
              </div>
            </div>
          );
        })}
      </div>
      <FormDialog open={!!edit} title={edit?.id ? 'Editar dato' : 'Nuevo dato'} fields={fields} initial={edit?.initial}
        onSubmit={save} onClose={() => setEdit(null)} />
    </Section>
  );
}
