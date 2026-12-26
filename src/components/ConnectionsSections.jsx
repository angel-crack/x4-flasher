import { useMemo, useState } from 'react';
import {
  Badge, Button, Text, Tooltip, makeStyles, tokens,
} from '@fluentui/react-components';
import {
  Add20Regular, Calculator20Regular, DataBarVertical20Regular, DataUsage24Regular, Delete20Regular, Edit20Regular, Eye20Regular, PlugConnected24Regular,
} from '@fluentui/react-icons';
import Section from './Section.jsx';
import Calculator from './Calculator.jsx';
import FormDialog from './FormDialog.jsx';
import VisualDialog from './VisualDialog.jsx';
import { describe } from '../lib/calc.js';
import { time } from '../lib/format.js';

/**
 * Third-party APIs (connections; the own apps are in OwnApps.jsx) and the data items read from them.
 * A reader shows a data item through a screen of type "Un dato de tus conexiones".
 */

const byHand = (v) => !v.dataset; // not from an app's catalog
const OTHER_API = { name: '', kind: 'http', baseUrl: 'https://', audience: '', headerName: '' };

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

export function Connections({ api, connections, sources, reload, ask, setNotice, onExplore }) {
  const s = useConnStyles();
  const [edit, setEdit] = useState(null); // {initial, id?}

  const fields = [
    { key: 'name', label: 'Nombre', required: true },
    { key: 'baseUrl', label: 'URL base', required: true, placeholder: 'https://…' },
    { key: 'headerName', label: 'Cabecera con la clave (opcional)', placeholder: 'X-Api-Key o Authorization' },
    {
      key: 'secret', label: 'Valor de la clave', type: 'password', show: (v) => v.headerName,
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

  const remove = async (c) => {
    if (!await ask({ title: `¿Eliminar ${c.name}?`, body: 'No se puede deshacer.', actions: [{ label: 'Cancelar', value: false }, { label: 'Eliminar', appearance: 'primary', value: true }] })) return;
    try {
      await api(`connections/${c.id}`, { method: 'DELETE' });
      await reload();
    } catch (err) { setNotice({ intent: 'error', text: err.message }); }
  };

  return (
    <Section icon={<PlugConnected24Regular />} title="Otras APIs"
      action={<Button icon={<Add20Regular />} style={{ whiteSpace: 'nowrap' }} onClick={() => setEdit({ initial: OTHER_API })}>Añadir API</Button>}
      description="Servicios de terceros: cualquier API HTTPS, con clave opcional.">
      <div className={s.list}>
        {!connections.length && <Text className={s.muted}>Todavía no hay ninguna.</Text>}
        {connections.map((c) => {
          const used = sources.filter((x) => x.connectionId === c.id).length;
          return (
            <div key={c.id} className={s.row}>
              <div className={s.rowMain}>
                <div className={s.bar}>
                  <Text weight="semibold">{c.name}</Text>
                  <Badge appearance="tint" color="informative">API{c.hasSecret ? ' · con clave' : ''}</Badge>
                </div>
                <Text className={s.mono}>{c.baseUrl}</Text>
                {c.lastError && <Text size={200} style={{ color: tokens.colorPaletteRedForeground1 }}>{c.lastError}</Text>}
                {used > 0 && <Text size={200} className={s.muted}>{used === 1 ? '1 dato la usa' : `${used} datos la usan`}</Text>}
              </div>
              <div className={s.actions}>
                <Button icon={<Eye20Regular />} onClick={() => onExplore(c)}>Explorar</Button>
                <Tooltip content="Editar" relationship="label"><Button icon={<Edit20Regular />} appearance="subtle" onClick={() => setEdit({ id: c.id, initial: { ...c, secret: '' } })} /></Tooltip>
                <Tooltip content="Eliminar" relationship="label"><Button icon={<Delete20Regular />} appearance="subtle" onClick={() => remove(c)} /></Tooltip>
              </div>
            </div>
          );
        })}
      </div>
      <FormDialog open={!!edit} title={edit?.id ? 'Editar API' : 'Nueva API'} fields={fields} initial={edit?.initial}
        onSubmit={save} onClose={() => setEdit(null)} />
    </Section>
  );
}

function showJson(ask, s, title, data) {
  ask({ title, body: <pre className={s.pre}>{typeof data === 'string' ? data : JSON.stringify(data, null, 2)}</pre> });
}

// --- Sources ----------------------------------------------------------------------

export function Sources({ api, apps, connections, sources, devices, reload, ask, setNotice, onPlace }) {
  const s = useConnStyles();
  const [edit, setEdit] = useState(null);
  const [calc, setCalc] = useState(null); // { edit } or { start }
  const [look, setLook] = useState(null);
  const nameOf = (id) => sources.find((x) => x.id === id)?.name || '¿?';
  const connName = (id) => { const c = connections.find((x) => x.id === id); return apps.find((a) => a.key === c?.app)?.name || c?.name || '¿?'; };

  const others = useMemo(() => connections.filter((c) => !c.app), [connections]);
  const fields = useMemo(() => [
    { key: 'name', label: 'Nombre', required: true, placeholder: 'Mis tickets abiertos' },
    { key: 'connectionId', label: 'API', type: 'select', show: byHand, options: others.map((c) => ({ value: c.id, label: c.name })), placeholder: 'Elige una' },
    { key: 'path', label: 'Ruta', required: true, show: byHand, placeholder: '/api/…', hint: 'Se pide con GET a la URL base de la conexión + esta ruta.' },
    { key: 'select', label: 'Quedarse solo con (opcional)', show: byHand, placeholder: '/items', hint: 'JSON Pointer: /items, /items/0/title… Útil para que quepa en el lector.' },
    { key: 'limit', label: 'Cuántos registros trae', type: 'number', show: (v) => v.limit !== undefined, hint: 'La app pone el máximo.' },
    { key: 'refreshSeconds', label: 'Refrescar cada (segundos)', type: 'number', hint: 'Entre 30 y 86400. Mientras tanto el lector recibe la copia guardada.' },
    { key: 'maxBytes', label: 'Tamaño máximo (bytes)', type: 'number', show: byHand, hint: 'El lector tiene poca memoria: por defecto 8192.' },
  ], [others]);

  const save = async (v) => {
    // More records need more room; the reader only gets their lines.
    const path = v.limit === undefined ? v.path : v.path.replace(/([?&]limit=)\d+/, `$1${Math.max(Number(v.limit) || 1, 1)}`);
    const body = { name: v.name, connectionId: v.connectionId, path, select: v.select || '', refreshSeconds: Number(v.refreshSeconds) || 300, maxBytes: v.dataset ? 65536 : Number(v.maxBytes) || 8192, dataset: v.dataset || null, fields: v.fields || [] };
    if (edit.id) await api(`sources/${edit.id}`, { method: 'PUT', body });
    else await api('sources', { method: 'POST', body });
    await reload();
  };

  const preview = async (x) => {
    try {
      const r = await api(`sources/${x.id}/preview`, { method: 'POST' });
      showJson(ask, s, `Lo que recibe el lector: ${x.name}`, r.ok ? r.screen.lines.join('\n') : r.error);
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
    <Section icon={<DataUsage24Regular />} title="Tus datos"
      description="Lo que guardaste de tus apps y APIs. Haz cálculos con ellos y ponlos como gráficas en la pantalla de reposo, o como texto en una página del lector."
      action={<div className={s.actions}>
        <Button appearance="primary" icon={<Calculator20Regular />} style={{ whiteSpace: 'nowrap' }} disabled={!sources.length} onClick={() => setCalc({})}>Nuevo cálculo</Button>
        {others.length > 0 && <Button icon={<Add20Regular />} style={{ whiteSpace: 'nowrap' }} onClick={() => setEdit({ initial: { connectionId: others[0]?.id, path: '/', refreshSeconds: 300, maxBytes: 8192 } })}>Añadir a mano</Button>}
      </div>}>
      <div className={s.list}>
        {!sources.length && <Text className={s.muted}>Todavía no hay ninguno. Ve a Conexiones, busca en el catálogo de tus apps y guarda lo que quieras.</Text>}
        {sources.map((x) => {
          const users = devices.filter((d) => (d.settings?.screens || []).some((sc) => sc.type === 'data' && sc.sourceId === x.id)).length;
          return (
            <div key={x.id} className={s.row}>
              <div className={s.rowMain}>
                <Text weight="semibold">{x.name}</Text>
                {x.from ? <Text size={200}>{describe(x, nameOf)}</Text>
                  : x.dataset ? <Text size={200}>{connName(x.connectionId)} · {x.fields.map((f) => f.label).join(', ')}</Text>
                  : <Text className={s.mono}>{connName(x.connectionId)} · GET {x.path}{x.select ? ` → ${x.select}` : ''}</Text>}
                <Text size={200} className={s.muted}>{x.from ? 'Cálculo' : `Se actualiza cada ${time(Math.max(1, Math.round(x.refreshSeconds / 60)))}`} · en {users} lector{users === 1 ? '' : 'es'}</Text>
              </div>
              <div className={s.actions}>
                <Button icon={<DataBarVertical20Regular />} onClick={() => setLook(x)}>Gráfica</Button>
                <Tooltip content="Hacer un cálculo con esto" relationship="label"><Button icon={<Calculator20Regular />} appearance="subtle" onClick={() => setCalc({ start: x.id })} /></Tooltip>
                <Tooltip content="Ver como texto" relationship="label"><Button icon={<Eye20Regular />} appearance="subtle" onClick={() => preview(x)} /></Tooltip>
                <Tooltip content="Editar" relationship="label"><Button icon={<Edit20Regular />} appearance="subtle" onClick={() => (x.from ? setCalc({ edit: x }) : setEdit({ id: x.id, initial: { ...x, limit: x.dataset ? /[?&]limit=(\d+)/.exec(x.path)?.[1] : undefined } }))} /></Tooltip>
                <Tooltip content="Eliminar" relationship="label"><Button icon={<Delete20Regular />} appearance="subtle" onClick={() => remove(x)} /></Tooltip>
              </div>
            </div>
          );
        })}
      </div>
      {calc && <Calculator sources={sources} edit={calc.edit} start={calc.start} onClose={() => setCalc(null)}
        onSaved={async (doc) => { await reload(); setCalc(null); setLook(doc); }} />}
      {look && <VisualDialog source={look} devices={devices} onClose={() => setLook(null)} onPlace={(...a) => { setLook(null); onPlace(...a); }} />}
      <FormDialog open={!!edit} title={edit?.id ? 'Editar dato' : 'Nuevo dato'} fields={fields} initial={edit?.initial}
        onSubmit={save} onClose={() => setEdit(null)} />
    </Section>
  );
}
