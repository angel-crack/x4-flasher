import { useMemo, useState } from 'react';
import {
  Badge, Button, Menu, MenuItem, MenuList, MenuPopover, MenuTrigger, Text, Tooltip, makeStyles, tokens,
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

const PRESETS = {
  negentropix: { name: 'Negentropix', kind: 'auth0', baseUrl: 'https://negentropix.app', audience: 'https://api.negentropix.app' },
  mylife: { name: 'MyLife', kind: 'auth0', baseUrl: 'https://life.negentropix.app', audience: 'https://life.negentropix.app' },
  http: { name: '', kind: 'http', baseUrl: 'https://', audience: '', headerName: '' },
};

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
  bar: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' },
  pre: {
    margin: 0, padding: '12px', maxHeight: '50vh', overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all',
    backgroundColor: '#111', color: '#d6d6d6', borderRadius: tokens.borderRadiusLarge,
    fontFamily: tokens.fontFamilyMonospace, fontSize: '12px',
  },
});

// --- Connections ----------------------------------------------------------------

export function Connections({ api, connections, sources, reload, ask, setNotice, connectEnabled }) {
  const s = useConnStyles();
  const [edit, setEdit] = useState(null); // {initial, id?}
  const [test, setTest] = useState(null); // connection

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
    } catch (err) { setNotice({ intent: 'error', text: err.message }); }
  };

  const disconnect = async (c) => {
    if (!await ask({ title: `¿Desconectar ${c.name}?`, body: 'Se borra la autorización guardada. Los dispositivos dejarán de recibir sus datos hasta que la conectes otra vez.', actions: [{ label: 'Cancelar', value: false }, { label: 'Desconectar', appearance: 'primary', value: true }] })) return;
    await api(`connections/${c.id}/disconnect`, { method: 'POST' });
    await reload();
  };

  const remove = async (c) => {
    if (!await ask({ title: `¿Eliminar ${c.name}?`, body: 'No se puede deshacer.', actions: [{ label: 'Cancelar', value: false }, { label: 'Eliminar', appearance: 'primary', value: true }] })) return;
    try {
      await api(`connections/${c.id}`, { method: 'DELETE' });
      await reload();
    } catch (err) { setNotice({ intent: 'error', text: err.message }); }
  };

  const addMenu = (
    <Menu>
      <MenuTrigger disableButtonEnhancement><Button icon={<Add20Regular />}>Añadir</Button></MenuTrigger>
      <MenuPopover>
        <MenuList>
          <MenuItem onClick={() => setEdit({ initial: PRESETS.negentropix })}>Negentropix</MenuItem>
          <MenuItem onClick={() => setEdit({ initial: PRESETS.mylife })}>MyLife</MenuItem>
          <MenuItem onClick={() => setEdit({ initial: PRESETS.http })}>Otra API…</MenuItem>
        </MenuList>
      </MenuPopover>
    </Menu>
  );

  return (
    <Section icon={<PlugConnected24Regular />} title="Conexiones" action={addMenu}
      description={connectEnabled ? 'Tus apps de donde salen los datos. Negentropix y MyLife se autorizan una vez con tu cuenta; el servidor renueva el acceso solo.' : 'Tus apps de donde salen los datos. (Este servidor aún no tiene configurada la conexión con Auth0: por ahora solo APIs con clave.)'}>
      <div className={s.list}>
        {!connections.length && <Text className={s.muted}>Todavía no hay conexiones. Empieza por Negentropix o MyLife.</Text>}
        {connections.map((c) => {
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
                <Text size={200} className={s.muted}>{used} dato{used === 1 ? '' : 's'} la usan</Text>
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
    await api(`sources/${x.id}`, { method: 'DELETE' });
    await reload();
  };

  return (
    <Section icon={<DataUsage24Regular />} title="Datos"
      description="Cada dato es una llamada a una conexión. Luego, en Pantallas, eliges qué datos muestra cada lector."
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
