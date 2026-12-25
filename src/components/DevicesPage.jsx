import { useCallback, useEffect, useState } from 'react';
import {
  Badge, Button, Card, CardHeader, Checkbox, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle,
  Dropdown, Field, Input, MessageBar, MessageBarBody, Option, Spinner, SpinButton, Switch, Text, Textarea, Tooltip,
  makeStyles, tokens,
} from '@fluentui/react-components';
import {
  Add20Regular, ArrowDown20Regular, ArrowUp20Regular, Battery820Regular, Delete20Regular, Edit20Regular,
  Eye20Regular, LinkSquare20Regular, PersonCircle24Regular, Save20Regular, TabletSpeaker24Regular,
} from '@fluentui/react-icons';
import Section from './Section.jsx';
import { useApi, useAuth } from '../auth.jsx';
import SleepMirror from './SleepMirror.jsx';
import SleepDesigner from './SleepDesigner.jsx';
import SleepGallery from './SleepGallery.jsx';
import { useDialog } from './useDialog.jsx';
import { Connections, Sources } from './ConnectionsSections.jsx';

// ?connected=… / ?connectError=… after Auth0 sends the browser back from Connect.
// Read once at load: the page can mount more than once while sign-in settles,
// and the first mount already cleans the address.
const RETURN_PARAMS = new URLSearchParams(window.location.hash.split('?')[1] || '');
function readNotice() {
  const q = RETURN_PARAMS;
  if (q.get('connectError')) return { intent: 'error', text: q.get('connectError') };
  return null;
}
const justConnectedId = () => RETURN_PARAMS.get('connected');

const useStyles = makeStyles({
  list: { display: 'flex', flexDirection: 'column', gap: '12px' },
  row: { display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' },
  meta: { display: 'flex', gap: '14px', flexWrap: 'wrap', color: tokens.colorNeutralForeground3 },
  muted: { color: tokens.colorNeutralForeground3 },
  screen: { display: 'grid', gridTemplateColumns: '1fr auto', gap: '8px', padding: '10px', alignItems: 'start', flexShrink: 0 },
  screenFields: { display: 'flex', flexDirection: 'column', gap: '8px' },
  screenBtns: { display: 'flex', flexDirection: 'column' },
  code: { fontFamily: tokens.fontFamilyMonospace, fontSize: '28px', letterSpacing: '6px', textAlign: 'center' },
  // The X4 Pro screen (480×800): lines come padded for a fixed-width font, so keep the spaces.
  paper: {
    width: '360px', aspectRatio: '480 / 800', margin: '0 auto', padding: '20px 18px', boxSizing: 'border-box',
    backgroundColor: '#e9e7e1', color: '#111', borderRadius: '6px', border: '10px solid #2a2a2a',
    overflow: 'hidden', display: 'flex', flexDirection: 'column', gap: '2px',
  },
  paperSmall: { width: '270px', padding: '14px 12px', border: '7px solid #2a2a2a', fontSize: '0.75em' },
  paperTitle: { fontFamily: 'Georgia, serif', fontSize: '1.25em', fontWeight: 700, borderBottom: '2px solid #111', paddingBottom: '6px', marginBottom: '6px' },
  paperLine: { fontFamily: 'Menlo, Consolas, monospace', fontSize: '0.82em', lineHeight: 1.45, whiteSpace: 'pre', overflow: 'hidden' },
  paperFoot: { marginTop: 'auto', fontSize: '0.7em', color: '#666', textAlign: 'right' },
  tiles: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))', gap: '8px' },
  tile: { padding: '10px 12px', cursor: 'pointer', gap: '2px', flexShrink: 0 },
  group: { display: 'flex', flexDirection: 'column', gap: '6px' },
  empty: { display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap', justifyContent: 'space-between' },
  pager: { display: 'flex', justifyContent: 'center', gap: '8px', alignItems: 'center', marginTop: '10px' },
});

const rel = (iso) => {
  if (!iso) return 'nunca';
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return 'hace un momento';
  if (s < 5400) return `hace ${Math.round(s / 60)} min`;
  if (s < 129600) return `hace ${Math.round(s / 3600)} h`;
  return new Date(iso).toLocaleDateString();
};

export default function DevicesPage() {
  const s = useStyles();
  const auth = useAuth();
  const api = useApi();
  const [devices, setDevices] = useState(null);
  const [types, setTypes] = useState([]);
  const [connections, setConnections] = useState([]);
  const [sources, setSources] = useState([]);
  const [presets, setPresets] = useState([]);
  const [notice, setNotice] = useState(readNotice);
  const [justConnected] = useState(justConnectedId);
  const [error, setError] = useState(null);
  const [pairOpen, setPairOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [preview, setPreview] = useState(null);
  const [designing, setDesigning] = useState(null);
  const { ask, element: dialog } = useDialog();

  const load = useCallback(async () => {
    try {
      const [d, t, c, src, pr] = await Promise.all([api('devices'), api('devices/screen-types'), api('connections'), api('sources'), api('presets')]);
      setDevices(d);
      setPresets(pr);
      setTypes(t);
      setConnections(c);
      setSources(src);
      setError(null);
    } catch (e) {
      setError(e.message);
      setDevices([]);
    }
  }, [api]);

  useEffect(() => { if (auth.signedIn) load(); }, [auth.signedIn, load]);
  useEffect(() => {
    if (window.location.hash.includes('?')) window.history.replaceState({}, '', `${window.location.pathname}#/devices`);
  }, []);

  if (!auth.available) {
    return (
      <Section icon={<TabletSpeaker24Regular />} title="Tus lectores" description="La gestión de lectores necesita el servidor de eink.negentropix.app.">
        <MessageBar intent="info"><MessageBarBody>{auth.loading ? 'Comprobando el servidor…' : 'Esta copia de la web no tiene servidor (por ejemplo, GitHub Pages). El flasher sí funciona.'}</MessageBarBody></MessageBar>
      </Section>
    );
  }
  if (auth.loading) return <Spinner label="Cargando…" />;
  if (!auth.signedIn) {
    return (
      <Section icon={<PersonCircle24Regular />} title="Inicia sesión" description="Entra con tu cuenta de Negentropix para emparejar y gestionar tus lectores.">
        {auth.error && (
          <MessageBar intent="error"><MessageBarBody>
            <strong>No se pudo iniciar sesión.</strong> {auth.error}
            {/not authorized to access resource server/i.test(auth.error) && <> Revisa en Auth0 que la app tenga acceso de usuario autorizado a la API (APIs → eink API → Application Access).</>}
          </MessageBarBody></MessageBar>
        )}
        <div className={s.row}><Button appearance="primary" onClick={auth.login}>Iniciar sesión</Button></div>
      </Section>
    );
  }

  // No reader yet (or no pairing firmware): the web plays the reader's part.
  const simulate = async () => {
    try {
      const r = await fetch('api/device/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model: 'simulado', firmware: 'navegador' }) });
      const { code } = await r.json();
      const d = await api('devices/claim', { method: 'POST', body: { code, name: 'Lector de prueba' } });
      await load();
      setEditing(d);
    } catch (e) {
      setError(e.message);
    }
  };

  const remove = async (d) => {
    const go = await ask({
      title: `¿Olvidar “${d.name}”?`,
      body: <p>Su token deja de funcionar al momento. Para volver a usarlo tendrás que emparejarlo otra vez.</p>,
      actions: [{ label: 'Cancelar', value: false }, { label: 'Olvidar', appearance: 'primary' }],
    });
    if (!go) return;
    await api(`devices/${d.id}`, { method: 'DELETE' }).catch((e) => setError(e.message));
    load();
  };

  return (
    <div className={s.list}>
      <Section
        icon={<TabletSpeaker24Regular />}
        title="Tus lectores"
        description="Cada lector emparejado pide sus pantallas a este servidor cada pocos minutos."
        action={<Button appearance="primary" style={{ whiteSpace: 'nowrap' }} icon={<Add20Regular />} onClick={() => setPairOpen(true)}>Emparejar lector</Button>}
      >
        {notice && <MessageBar intent={notice.intent}><MessageBarBody>{notice.text}</MessageBarBody></MessageBar>}
        {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
        {devices === null ? <Spinner size="tiny" label="Cargando lectores…" />
          : devices.length === 0 ? (
            <Card appearance="filled-alternative">
              <div className={s.empty}>
                <div>
                  <Text weight="semibold">Todavía no tienes lectores.</Text><br />
                  <Text size={200} className={s.muted}>Crea uno de prueba para ver aquí mismo cómo quedarían tus pantallas, sin el X4.</Text>
                </div>
                <Button appearance="primary" icon={<Eye20Regular />} onClick={simulate}>Probar con un lector simulado</Button>
              </div>
            </Card>
          ) : devices.map((d) => (
            <Card key={d.id} appearance="outline">
              <CardHeader
                header={<Text weight="semibold" size={400}>{d.name}</Text>}
                description={
                  <div className={s.meta}>
                    <span>{d.model || 'modelo desconocido'}</span>
                    <span>{d.firmware || 'firmware ?'}</span>
                    {d.battery != null && <span><Battery820Regular /> {d.battery} %</span>}
                    <span>Última conexión: {rel(d.lastSeenAt)}</span>
                  </div>
                }
                action={d.model === 'simulado' ? <Badge appearance="tint" color="informative">Simulado</Badge> : d.lastSeenAt && Date.now() - new Date(d.lastSeenAt) < 3600e3 ? <Badge color="success">En línea</Badge> : <Badge appearance="outline">Sin conexión</Badge>}
              />
              <div className={s.row}>
                <Button icon={<Edit20Regular />} onClick={() => setEditing(d)}>Pantallas</Button>
                <Button icon={<Eye20Regular />} onClick={async () => setPreview({ device: d, feed: await api(`devices/${d.id}/feed`), page: 0 })}>Vista previa</Button>
                <Button appearance="subtle" icon={<Delete20Regular />} onClick={() => remove(d)}>Olvidar</Button>
              </div>
              <SleepMirror device={d} onDesign={() => setDesigning({ device: d })} onGallery={() => setDesigning({ device: d, gallery: true })} />
            </Card>
          ))}
        {devices?.length > 0 && !devices.some((d) => d.model === 'simulado') && (
          <Text size={200} className={s.muted}>
            ¿Quieres probar pantallas sin tocar tu lector? <Button size="small" appearance="transparent" onClick={simulate}>Crear un lector simulado</Button>
          </Text>
        )}
      </Section>

      <Connections api={api} connections={connections} sources={sources} reload={load} ask={ask} setNotice={setNotice}
        connectEnabled={!!auth.config?.connectEnabled} justConnected={justConnected} />
      <Sources api={api} connections={connections} sources={sources} devices={devices || []} reload={load} ask={ask} setNotice={setNotice} />

      {pairOpen && <PairDialog onClose={(changed) => { setPairOpen(false); if (changed) load(); }} />}
      {editing && <ScreensDialog device={editing} types={types} sources={sources} presets={presets} onClose={(changed) => { setEditing(null); if (changed) load(); }} />}
      {designing?.gallery && (
        <SleepGallery device={designing.device} onChanged={load} onClose={() => setDesigning(null)}
          onEdit={(start) => setDesigning({ device: designing.device, start })} />
      )}
      {designing && !designing.gallery && (
        <SleepDesigner device={designing.device} start={designing.start} sources={sources}
          onGallery={() => setDesigning({ device: designing.device, gallery: true })}
          onClose={(changed) => { setDesigning(null); if (changed) load(); }} />
      )}
      {preview && <PreviewDialog preview={preview} setPreview={setPreview} />}
      {dialog}
    </div>
  );
}

function PairDialog({ onClose }) {
  const s = useStyles();
  const api = useApi();
  const [code, setCode] = useState('');
  const [name, setName] = useState('Mi X4 Pro');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  // Without pairing firmware yet, the web can play the reader's part to try the flow.
  const simulate = async () => {
    const r = await fetch('api/device/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model: 'simulado', firmware: 'navegador' }) });
    setCode((await r.json()).code);
  };

  const claim = async () => {
    setBusy(true);
    try {
      await api('devices/claim', { method: 'POST', body: { code, name } });
      onClose(true);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(_, d) => !d.open && onClose(false)}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>Emparejar un lector</DialogTitle>
          <DialogContent className={s.list}>
            <Text>En el X4 Pro, abre <strong>Ajustes → eink.negentropix.app → Emparejar</strong>. Verás un código de 6 letras; escríbelo aquí. Caduca a los 10 minutos.</Text>
            <Field label="Código del lector">
              <Input className={s.code} value={code} maxLength={8} onChange={(_, d) => setCode(d.value.toUpperCase())} placeholder="ABC234" />
            </Field>
            <Field label="Nombre"><Input value={name} onChange={(_, d) => setName(d.value)} /></Field>
            {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
            <Text size={200} className={s.muted}>
              ¿Tu firmware aún no empareja? <Button size="small" appearance="transparent" icon={<LinkSquare20Regular />} onClick={simulate}>Simular un lector</Button>
            </Text>
          </DialogContent>
          <DialogActions>
            <Button onClick={() => onClose(false)}>Cancelar</Button>
            <Button appearance="primary" disabled={code.length < 4 || busy} onClick={claim}>{busy ? 'Emparejando…' : 'Emparejar'}</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

// Screens anyone can add, and the generic one for advanced use.
const BASIC = [
  { type: 'status', label: 'Estado y hora', description: 'Fecha, hora y nombre del lector.' },
  { type: 'text', label: 'Texto libre', description: 'Lo que escribas, tal cual.', init: { title: '', body: '' } },
];
const ADVANCED = { type: 'data', label: 'Un dato de tus conexiones', description: 'Cualquier llamada a una API conectada (sección Datos).' };

function Paper({ screen, small }) {
  const s = useStyles();
  return (
    <div className={small ? `${s.paper} ${s.paperSmall}` : s.paper}>
      <div className={s.paperTitle}>{screen.title}</div>
      {screen.lines.map((l, i) => <div key={i} className={s.paperLine}>{l || ' '}</div>)}
      {screen.updatedAt && <div className={s.paperFoot}>act. {screen.updatedAt}</div>}
    </div>
  );
}

function ScreenPicker({ presets, onPick, onCancel }) {
  const s = useStyles();
  const tile = (t, disabled) => (
    <Card key={t.type} className={s.tile} appearance={disabled ? 'subtle' : 'outline'} disabled={disabled}
      onClick={disabled ? undefined : () => onPick(t)}>
      <Text weight="semibold">{t.label}</Text>
      <Text size={200} className={s.muted}>{t.description}</Text>
    </Card>
  );
  const apps = [...new Map(presets.map((p) => [p.app, p.appName])).entries()];
  return (
    <Card appearance="filled-alternative" className={s.list} style={{ flexShrink: 0 }}>
      {apps.map(([app, appName]) => {
        const list = presets.filter((p) => p.app === app);
        const connected = list.some((p) => p.connected);
        return (
          <div key={app} className={s.group}>
            <Text weight="semibold">{appName}{!connected && <Text size={200} className={s.muted}> · conéctala abajo, en Conexiones, para usar estas</Text>}</Text>
            <div className={s.tiles}>{list.map((p) => tile(p, !connected))}</div>
          </div>
        );
      })}
      <div className={s.group}>
        <Text weight="semibold">Básicas</Text>
        <div className={s.tiles}>{BASIC.map((b) => tile(b))}</div>
      </div>
      <div className={s.group}>
        <Text weight="semibold" className={s.muted}>Avanzado</Text>
        <div className={s.tiles}>{tile(ADVANCED)}</div>
      </div>
      <div><Button appearance="subtle" onClick={onCancel}>Cancelar</Button></div>
    </Card>
  );
}

function ScreensDialog({ device, types, sources, presets, onClose }) {
  const s = useStyles();
  const api = useApi();
  const [name, setName] = useState(device.name);
  const [refresh, setRefresh] = useState(device.settings.refreshMinutes || 15);
  const [screens, setScreens] = useState(device.settings.screens?.length ? device.settings.screens : [{ type: 'status' }]);
  const [picking, setPicking] = useState(!device.settings.screens?.length);
  const [shown, setShown] = useState({}); // index → screen preview (or 'loading')
  const [error, setError] = useState(null);
  const [sleep, setSleep] = useState({ enabled: false, refreshMinutes: 5, ...device.settings.sleep });
  const [sleepPic, setSleepPic] = useState(null); // data URL, 'loading', or { error }
  const sleepCount = screens.filter((x) => x.sleep).length;
  const presetOf = (t) => presets.find((p) => p.type === t);
  const label = (t) => presetOf(t) ? `${presetOf(t).appName} · ${presetOf(t).label}` : BASIC.concat(ADVANCED).find((x) => x.type === t)?.label || types.find((x) => x.type === t)?.label || t;

  const update = (i, patch) => {
    setScreens((l) => l.map((x, j) => (j === i ? { ...x, ...patch } : x)));
    setShown((m) => ({ ...m, [i]: undefined }));
    setSleepPic(null);
  };
  const lookSleep = async () => {
    setSleepPic('loading');
    try {
      const r = await api(`devices/${device.id}/sleep-preview`, { method: 'POST', body: { screens } });
      setSleepPic(r.png);
    } catch (e) {
      setSleepPic({ error: e.message });
    }
  };
  const move = (i, dir) => {
    setScreens((l) => {
      const n = [...l];
      [n[i], n[i + dir]] = [n[i + dir], n[i]];
      return n;
    });
    setShown({});
  };
  const add = (t) => {
    const p = presetOf(t.type);
    const options = p?.options.length ? Object.fromEntries(p.options.map((o) => [o.key, o.default])) : undefined;
    const sc = { type: t.type, ...(t.init || {}), ...(options ? { options } : {}) };
    setScreens((l) => [...l, sc]);
    setPicking(false);
    if (p) look(screens.length, sc);
  };
  const look = async (i, sc) => {
    setShown((m) => ({ ...m, [i]: 'loading' }));
    try {
      const screen = await api('presets/preview', { method: 'POST', body: { type: sc.type, options: sc.options, timezone: device.settings.timezone } });
      setShown((m) => ({ ...m, [i]: { ...screen, title: sc.title || screen.title } }));
    } catch (e) {
      setShown((m) => ({ ...m, [i]: { title: label(sc.type), lines: ['No se pudo cargar:', e.message] } }));
    }
  };

  const save = async () => {
    try {
      await api(`devices/${device.id}`, { method: 'PATCH', body: { name, settings: { refreshMinutes: refresh, screens, sleep: { enabled: sleep.enabled, refreshMinutes: sleep.refreshMinutes } } } });
      onClose(true);
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <Dialog open onOpenChange={(_, d) => !d.open && onClose(false)}>
      <DialogSurface style={{ maxWidth: 680 }}>
        <DialogBody>
          <DialogTitle>{device.name} · pantallas</DialogTitle>
          <DialogContent className={s.list}>
            <div className={s.row}>
              <Field label="Nombre" style={{ flex: 1 }}><Input value={name} onChange={(_, d) => setName(d.value)} /></Field>
              <Field label="Actualizar cada (min)">
                <SpinButton value={refresh} min={1} max={1440} onChange={(_, d) => setRefresh(d.value ?? (parseInt(d.displayValue, 10) || refresh))} />
              </Field>
            </div>
            {screens.map((sc, i) => {
              const p = presetOf(sc.type);
              return (
                <Card key={i} appearance="outline" className={s.screen}>
                  <div className={s.screenFields}>
                    <div className={s.row} style={{ justifyContent: 'space-between', alignItems: 'center' }}>
                      <Text weight="semibold">{i + 1}. {label(sc.type)}</Text>
                      <Checkbox label="En reposo" checked={!!sc.sleep} disabled={!sc.sleep && sleepCount >= 4}
                        onChange={(_, d) => update(i, { sleep: d.checked || undefined })} />
                    </div>
                    {p && <Text size={200} className={s.muted}>{p.description}</Text>}
                    {p && (
                      <div className={s.row} style={{ alignItems: 'flex-end' }}>
                        {p.options.map((o) => (
                          <Field key={o.key} label={o.label} size="small">
                            <SpinButton style={{ width: 80 }} min={o.lo} max={o.hi} value={sc.options?.[o.key] ?? o.default}
                              onChange={(_, d) => update(i, { options: { ...sc.options, [o.key]: d.value ?? (parseInt(d.displayValue, 10) || o.default) } })} />
                          </Field>
                        ))}
                        <Input style={{ flex: 1, minWidth: 140 }} placeholder="Título (opcional)" value={sc.title || ''} onChange={(_, d) => update(i, { title: d.value })} />
                        <Button icon={<Eye20Regular />} onClick={() => (shown[i] ? setShown((m) => ({ ...m, [i]: undefined })) : look(i, sc))}>
                          {shown[i] ? 'Ocultar' : 'Ver'}
                        </Button>
                      </div>
                    )}
                    {p && shown[i] === 'loading' && <Spinner size="tiny" label="Trayendo tus datos…" />}
                    {p && shown[i] && shown[i] !== 'loading' && <Paper screen={shown[i]} small />}
                    {sc.type === 'data' && (
                      <>
                        <Dropdown placeholder={sources.length ? 'Elige un dato' : 'Primero añade datos (abajo, en Datos)'}
                          value={sources.find((x) => x.id === sc.sourceId)?.name || ''} selectedOptions={sc.sourceId ? [sc.sourceId] : []}
                          onOptionSelect={(_, d) => update(i, { sourceId: d.optionValue })}>
                          {sources.map((x) => <Option key={x.id} value={x.id}>{x.name}</Option>)}
                        </Dropdown>
                        <Input placeholder="Título (opcional; por defecto, el nombre del dato)" value={sc.title || ''} onChange={(_, d) => update(i, { title: d.value })} />
                      </>
                    )}
                    {sc.type === 'text' && (
                      <>
                        <Input placeholder="Título" value={sc.title || ''} onChange={(_, d) => update(i, { title: d.value })} />
                        <Textarea placeholder="Texto (una línea por renglón)" value={sc.body || ''} onChange={(_, d) => update(i, { body: d.value })} resize="vertical" />
                      </>
                    )}
                  </div>
                  <div className={s.screenBtns}>
                    <Tooltip content="Subir" relationship="label"><Button appearance="subtle" icon={<ArrowUp20Regular />} disabled={i === 0} onClick={() => move(i, -1)} /></Tooltip>
                    <Tooltip content="Bajar" relationship="label"><Button appearance="subtle" icon={<ArrowDown20Regular />} disabled={i === screens.length - 1} onClick={() => move(i, 1)} /></Tooltip>
                    <Tooltip content="Quitar" relationship="label"><Button appearance="subtle" icon={<Delete20Regular />} onClick={() => { setScreens((l) => l.filter((_, j) => j !== i)); setShown({}); }} /></Tooltip>
                  </div>
                </Card>
              );
            })}
            {picking
              ? <ScreenPicker presets={presets} onPick={add} onCancel={() => setPicking(false)} />
              : <div><Button icon={<Add20Regular />} disabled={screens.length >= 20} onClick={() => setPicking(true)}>Añadir pantalla</Button></div>}
            <Card appearance="filled-alternative" className={s.screen}>
              <div className={s.screenFields}>
                <div className={s.row} style={{ alignItems: 'center' }}>
                  <Switch label={<Text weight="semibold">Pantalla de reposo</Text>} checked={sleep.enabled}
                    onChange={(_, d) => setSleep((x) => ({ ...x, enabled: d.checked }))} />
                  <Field label="Despertar cada" orientation="horizontal" size="small">
                    <Dropdown style={{ minWidth: 110 }} value={`${sleep.refreshMinutes} min`} selectedOptions={[String(sleep.refreshMinutes)]}
                      onOptionSelect={(_, d) => setSleep((x) => ({ ...x, refreshMinutes: Number(d.optionValue) }))}>
                      {[5, 15, 30, 60].map((m) => <Option key={m} value={String(m)}>{`${m} min`}</Option>)}
                    </Dropdown>
                  </Field>
                  <Button icon={<Eye20Regular />} disabled={!sleepCount} onClick={() => (sleepPic ? setSleepPic(null) : lookSleep())}>
                    {sleepPic ? 'Ocultar' : 'Ver imagen'}
                  </Button>
                </div>
                <Text size={200} className={s.muted}>
                  Al dormir, el lector muestra las pantallas marcadas «En reposo» ({sleepCount}/4) sin gastar batería en mostrarlas.
                  Cada {sleep.refreshMinutes} min despierta unos segundos, pide los datos nuevos, redibuja si cambiaron y vuelve a dormir.
                  {' '}La agenda se mueve con la hora: también despierta cuando empieza o termina una reunión.
                  {sleep.refreshMinutes === 5 && ' A 5 min la batería dura unas 2–3 semanas; a 15 min, unas 3 veces más.'}
                </Text>
                {sleep.layout?.on && <Text size={200}>Ahora manda tu diseño propio (botón «Diseñar»): las casillas «En reposo» no se usan.</Text>}
                {sleep.enabled && !sleepCount && !sleep.layout?.on && <Text size={200}>Marca «En reposo» en al menos una pantalla.</Text>}
                {sleepPic === 'loading' && <Spinner size="tiny" label="Dibujando la imagen…" />}
                {sleepPic?.error && <Text size={200}>No se pudo dibujar: {sleepPic.error}</Text>}
                {typeof sleepPic === 'string' && sleepPic !== 'loading' && (
                  <img src={sleepPic} alt="Pantalla de reposo"
                    style={{ maxWidth: '100%', maxHeight: 400, alignSelf: 'flex-start', border: `1px solid ${tokens.colorNeutralStroke1}`, alignSelf: 'flex-start' }} />
                )}
              </div>
            </Card>
            {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
          </DialogContent>
          <DialogActions>
            <Button onClick={() => onClose(false)}>Cancelar</Button>
            <Button appearance="primary" icon={<Save20Regular />} onClick={save}>Guardar</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

function PreviewDialog({ preview, setPreview }) {
  const s = useStyles();
  const { feed, page } = preview;
  const screen = feed.screens[page];
  return (
    <Dialog open onOpenChange={(_, d) => !d.open && setPreview(null)}>
      <DialogSurface style={{ maxWidth: 460 }}>
        <DialogBody>
          <DialogTitle>{preview.device.name} · vista previa</DialogTitle>
          <DialogContent>
            <Paper screen={screen} />
            <div className={s.pager}>
              <Button size="small" disabled={page === 0} onClick={() => setPreview({ ...preview, page: page - 1 })}>Anterior</Button>
              <Text size={200}>{page + 1} / {feed.screens.length} · refresco {feed.refreshMinutes} min</Text>
              <Button size="small" disabled={page >= feed.screens.length - 1} onClick={() => setPreview({ ...preview, page: page + 1 })}>Siguiente</Button>
            </div>
          </DialogContent>
          <DialogActions><Button appearance="primary" onClick={() => setPreview(null)}>Cerrar</Button></DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
