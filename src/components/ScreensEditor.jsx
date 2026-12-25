import { useEffect, useRef, useState } from 'react';
import {
  Button, Checkbox, Dialog, DialogSurface, DialogTitle, Dropdown, Field, Input, Menu, MenuDivider, MenuGroup, MenuGroupHeader, MenuItem,
  MenuList, MenuPopover, MenuTrigger, MessageBar, MessageBarBody, Option, SpinButton, Spinner, Text, Textarea, Tooltip, makeStyles,
  mergeClasses, tokens,
} from '@fluentui/react-components';
import { Add20Regular, ArrowDown20Regular, ArrowUp20Regular, Delete20Regular, Dismiss20Regular } from '@fluentui/react-icons';
import { useApi } from '../auth.jsx';
import { useDialog } from './useDialog.jsx';

const MAX_SCREENS = 20;
const MAX_SLEEP = 4;
// Screens anyone can add, besides the ready-made ones of the connected apps.
const BASIC = [
  { type: 'status', label: 'Estado y hora', description: 'Fecha, hora y nombre del lector.' },
  { type: 'text', label: 'Texto libre', description: 'Lo que escribas, tal cual.', init: { title: '', body: '' } },
  { type: 'data', label: 'Un dato de tus conexiones', description: 'Una llamada a una API, de la sección Datos.' },
];

/** What a screen is called in lists. */
export function screenLabel(sc, presets) {
  return sc.title || presets.find((p) => p.type === sc.type)?.label || BASIC.find((b) => b.type === sc.type)?.label || sc.type;
}

const useStyles = makeStyles({
  surface: { maxWidth: '920px', width: '96vw', maxHeight: '94vh', padding: '20px', display: 'flex', flexDirection: 'column', gap: '14px', boxSizing: 'border-box' },
  bar: { display: 'flex', gap: '8px', alignItems: 'center' },
  grow: { flex: 1, minWidth: 0 },
  body: {
    display: 'grid', gridTemplateColumns: '220px minmax(0, 1fr) 264px', gap: '20px', minHeight: 0, flex: '1 1 auto', overflowY: 'auto',
    '@media (max-width: 860px)': { gridTemplateColumns: 'minmax(0, 1fr)' },
  },
  list: { display: 'flex', flexDirection: 'column', gap: '4px' },
  item: {
    display: 'flex', gap: '10px', alignItems: 'baseline', padding: '8px 10px', borderRadius: tokens.borderRadiusMedium, border: '1px solid transparent',
    backgroundColor: 'transparent', color: 'inherit', font: 'inherit', textAlign: 'left', cursor: 'pointer', width: '100%', boxSizing: 'border-box',
    ':hover': { backgroundColor: tokens.colorNeutralBackground1Hover },
    ':focus-visible': { outline: `2px solid ${tokens.colorStrokeFocus2}` },
  },
  add: { justifyContent: 'flex-start', paddingLeft: '6px' },
  on: { backgroundColor: tokens.colorNeutralBackground1Selected, border: `1px solid ${tokens.colorBrandStroke1}` },
  num: { color: tokens.colorNeutralForeground3, fontVariantNumeric: 'tabular-nums', minWidth: '1.2em' },
  name: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  form: { display: 'flex', flexDirection: 'column', gap: '12px', minWidth: 0 },
  muted: { color: tokens.colorNeutralForeground3 },
  frame: { width: '240px', padding: '10px 10px 22px', backgroundColor: '#4a4a4a', borderRadius: '12px', justifySelf: 'center', alignSelf: 'start' },
  paper: { position: 'relative', height: '400px', backgroundColor: '#e9e7e1', color: '#333', display: 'grid', placeItems: 'center', textAlign: 'center', overflow: 'hidden' },
  img: { display: 'block', width: '240px', height: '400px', mixBlendMode: 'multiply', gridArea: '1 / 1' },
  stale: { opacity: 0.35 },
  wait: { gridArea: '1 / 1', zIndex: 1, padding: '0 16px' },
  foot: { display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap', borderTop: `1px solid ${tokens.colorNeutralStroke2}`, paddingTop: '14px' },
});

/** The pages the reader shows in Más → Pantallas eink: pick, order and adjust them, seeing each as the reader draws it. */
export default function ScreensEditor({ device, sources, presets, onClose }) {
  const s = useStyles();
  const api = useApi();
  const { ask, element: dialog } = useDialog();
  const saved = device.settings;
  const [screens, setScreens] = useState(saved.screens?.length ? saved.screens : [{ type: 'status' }]);
  const [at, setAt] = useState(0);
  const [refresh, setRefresh] = useState(saved.refreshMinutes || 15);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [pics, setPics] = useState({}); // what a page depends on → { png } or { error }
  const last = useRef(null);

  const sc = screens[at];
  const preset = presets.find((p) => p.type === sc.type);
  const custom = !!saved.sleep?.layout?.on;
  const ready = sc.type !== 'data' || !!sc.sourceId;
  const key = JSON.stringify([sc, at, screens.length]);
  const pic = pics[key];
  if (pic?.png) last.current = pic.png;

  useEffect(() => {
    if (pic || !ready) return undefined;
    let alive = true;
    const t = setTimeout(async () => {
      let r;
      try {
        r = await api(`devices/${device.id}/page-preview`, { method: 'POST', body: { screen: sc, page: at + 1, total: screens.length } });
      } catch (e) { r = { error: e.message }; }
      if (alive) setPics((m) => ({ ...m, [key]: r }));
    }, last.current ? 350 : 0);
    return () => { alive = false; clearTimeout(t); };
  }, [api, device.id, key, pic, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  const change = (next, to = at) => { setScreens(next); setAt(to); setDirty(true); setError(null); };
  const patch = (p) => change(screens.map((x, i) => (i === at ? { ...x, ...p } : x)));
  const move = (dir) => {
    const n = [...screens];
    [n[at], n[at + dir]] = [n[at + dir], n[at]];
    change(n, at + dir);
  };
  const remove = () => change(screens.filter((_, i) => i !== at), Math.max(0, Math.min(at, screens.length - 2)));
  const add = (type, init) => {
    const p = presets.find((x) => x.type === type);
    const options = p?.options.length ? { options: Object.fromEntries(p.options.map((o) => [o.key, o.default])) } : {};
    change([...screens, { type, ...init, ...options }], screens.length);
  };
  const number = (d, fallback) => d.value ?? (parseInt(d.displayValue, 10) || fallback);

  const save = async () => {
    const empty = screens.findIndex((x) => x.type === 'data' && !x.sourceId);
    if (empty >= 0) { setAt(empty); setError('Elige qué dato muestra esta página, o quítala.'); return; }
    setSaving(true);
    try {
      await api(`devices/${device.id}`, { method: 'PATCH', body: { settings: { refreshMinutes: refresh, screens } } });
      onClose(true);
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  };
  const close = async () => {
    if (dirty && !await ask({
      title: '¿Salir sin guardar?', body: 'Se pierden los cambios de estas páginas.',
      actions: [{ label: 'Seguir editando', value: false }, { label: 'Salir sin guardar', appearance: 'primary' }],
    })) return;
    onClose(false);
  };

  const apps = [...new Map(presets.map((p) => [p.app, p])).values()];
  const sleepCount = screens.filter((x) => x.sleep).length;

  return (
    <>
      <Dialog open onOpenChange={(_, d) => !d.open && close()}>
        <DialogSurface className={s.surface}>
          <div className={s.bar}>
            <DialogTitle className={s.grow}>Pantallas eink · {device.name}</DialogTitle>
            <Tooltip content="Cerrar" relationship="label"><Button appearance="subtle" icon={<Dismiss20Regular />} onClick={close} /></Tooltip>
          </div>
          <Text size={200} className={s.muted}>Las páginas que pasas con los botones en el lector, en Más → Pantallas eink. No son la pantalla de reposo.</Text>
          {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}

          <div className={s.body}>
            <div className={s.list}>
              {screens.map((x, i) => (
                <button key={i} type="button" data-page={i} aria-pressed={i === at} className={mergeClasses(s.item, i === at && s.on)} onClick={() => setAt(i)}>
                  <span className={s.num}>{i + 1}</span>
                  <Text className={s.name} weight={i === at ? 'semibold' : 'regular'}>{screenLabel(x, presets)}</Text>
                </button>
              ))}
              <Menu>
                <MenuTrigger disableButtonEnhancement><Button appearance="subtle" className={s.add} icon={<Add20Regular />} disabled={screens.length >= MAX_SCREENS}>Añadir página</Button></MenuTrigger>
                <MenuPopover><MenuList>
                  {apps.map((a) => (
                    <MenuGroup key={a.app}>
                      <MenuGroupHeader>{a.appName}{a.connected ? '' : ' · sin conectar'}</MenuGroupHeader>
                      {presets.filter((p) => p.app === a.app).map((p) => <MenuItem key={p.type} disabled={!p.connected} onClick={() => add(p.type)}>{p.label}</MenuItem>)}
                    </MenuGroup>
                  ))}
                  <MenuDivider />
                  {BASIC.map((b) => <MenuItem key={b.type} disabled={b.type === 'data' && !sources.length} onClick={() => add(b.type, b.init)}>{b.label}</MenuItem>)}
                </MenuList></MenuPopover>
              </Menu>
            </div>

            <div className={s.form}>
              <div className={s.bar}>
                <Text weight="semibold" size={400} className={mergeClasses(s.grow, s.name)}>{preset ? `${preset.appName} · ${preset.label}` : BASIC.find((b) => b.type === sc.type)?.label || sc.type}</Text>
                <Tooltip content="Subir" relationship="label"><Button size="small" appearance="subtle" icon={<ArrowUp20Regular />} disabled={at === 0} onClick={() => move(-1)} /></Tooltip>
                <Tooltip content="Bajar" relationship="label"><Button size="small" appearance="subtle" icon={<ArrowDown20Regular />} disabled={at === screens.length - 1} onClick={() => move(1)} /></Tooltip>
                <Tooltip content="Quitar" relationship="label"><Button size="small" appearance="subtle" icon={<Delete20Regular />} disabled={screens.length === 1} onClick={remove} /></Tooltip>
              </div>
              <Text size={200} className={s.muted}>{preset?.description || BASIC.find((b) => b.type === sc.type)?.description}</Text>
              {sc.type === 'data' && (
                <Field label="Dato">
                  <Dropdown placeholder="Elige un dato" value={sources.find((x) => x.id === sc.sourceId)?.name || ''} selectedOptions={sc.sourceId ? [sc.sourceId] : []}
                    onOptionSelect={(_, d) => patch({ sourceId: d.optionValue })}>
                    {sources.map((x) => <Option key={x.id} value={x.id}>{x.name}</Option>)}
                  </Dropdown>
                </Field>
              )}
              {preset?.options.map((o) => (
                <Field key={o.key} label={o.label}>
                  <SpinButton style={{ width: 110 }} min={o.lo} max={o.hi} value={sc.options?.[o.key] ?? o.default}
                    onChange={(_, d) => patch({ options: { ...sc.options, [o.key]: Math.min(Math.max(number(d, o.default), o.lo), o.hi) } })} />
                </Field>
              ))}
              {sc.type !== 'status' && (
                <Field label="Título"><Input maxLength={60} placeholder={sc.type === 'text' ? 'Sin título' : 'El de siempre'} value={sc.title || ''} onChange={(_, d) => patch({ title: d.value })} /></Field>
              )}
              {sc.type === 'text' && <Field label="Texto"><Textarea rows={7} resize="vertical" value={sc.body || ''} onChange={(_, d) => patch({ body: d.value })} /></Field>}
              {!custom && (
                <Checkbox label="Mostrar también en la pantalla de reposo automática" checked={!!sc.sleep} disabled={!sc.sleep && sleepCount >= MAX_SLEEP}
                  onChange={(_, d) => patch({ sleep: d.checked || undefined })} />
              )}
            </div>

            <div className={s.frame}>
              <div className={s.paper}>
                {last.current && ready && <img className={mergeClasses(s.img, !pic?.png && s.stale)} src={pic?.png || last.current} alt={`Página ${at + 1} como se ve en el lector`} />}
                {!ready ? <span className={s.wait}>Elige un dato para ver la página.</span>
                  : pic?.error ? <span className={s.wait}>No se pudo dibujar: {pic.error}</span>
                    : !pic && !last.current && <span className={s.wait}><Spinner size="small" /></span>}
              </div>
            </div>
          </div>

          <div className={s.foot}>
            <Text>Pedir datos nuevos cada</Text>
            <SpinButton aria-label="Minutos entre actualizaciones" style={{ width: 90 }} value={refresh} min={1} max={1440}
              onChange={(_, d) => { setRefresh(Math.min(Math.max(number(d, refresh), 1), 1440)); setDirty(true); }} />
            <Text>min</Text>
            <span className={s.grow} />
            <Button onClick={close}>Cancelar</Button>
            <Button appearance="primary" disabled={saving || !dirty} onClick={save}>{saving ? 'Guardando…' : 'Guardar'}</Button>
          </div>
        </DialogSurface>
      </Dialog>
      {dialog}
    </>
  );
}
