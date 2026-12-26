import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge, Button, Checkbox, Dialog, DialogSurface, DialogTitle, Dropdown, Field, Input, Menu, MenuGroup, MenuGroupHeader, MenuItem, MenuList, MenuPopover, MenuTrigger,
  MessageBar, MessageBarBody, Option, Spinner, Switch, Text, Textarea, Tooltip, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import {
  Add20Regular, ArrowClockwise20Regular, ArrowUndo20Regular, Copy20Regular, Delete20Regular, Dismiss20Regular, LayoutColumnTwo20Regular, Library20Regular, Save20Regular,
} from '@fluentui/react-icons';
import { useApi } from '../auth.jsx';
import { ORIENTATIONS, gridOrigin, isWide, panelSize, reflow, turnedGrid } from '../lib/orientation.js';
import DataFields from './DataFields.jsx';
import { useDialog } from './useDialog.jsx';
import { CategoryInput } from './SleepGallery.jsx';

const MIN_W = 4;
const MIN_H = 2;
const MAX_WIDGETS = 16;

const useStyles = makeStyles({
  surface: { maxWidth: '1080px', width: '96vw', maxHeight: '96vh', height: '96vh', padding: '16px', display: 'flex', flexDirection: 'column', gap: '12px', boxSizing: 'border-box' },
  bar: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' },
  grow: { flex: 1 },
  body: { display: 'flex', gap: '20px', flex: 1, minHeight: 0, '@media (max-width: 760px)': { flexDirection: 'column', overflowY: 'auto' } },
  stage: { flex: '1 1 auto', minWidth: 0, minHeight: 0, display: 'flex', justifyContent: 'center', alignItems: 'flex-start', '@media (max-width: 760px)': { flex: '0 0 auto', height: '66vh' } },
  stageWide: { '@media (max-width: 760px)': { height: '62vw' } },
  side: { flex: '0 0 300px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '12px', paddingRight: '6px', '@media (max-width: 760px)': { flex: '0 0 auto', overflowY: 'visible' } },
  // The panel's own colours, whatever the web's theme.
  panel: { position: 'relative', backgroundColor: '#e9e7e1', outline: '8px solid #4a4a4a', borderRadius: '2px', margin: '8px', flexShrink: 0, overflow: 'hidden' },
  grid: { backgroundImage: 'linear-gradient(to right, rgba(0,0,0,.07) 1px, transparent 1px), linear-gradient(to bottom, rgba(0,0,0,.07) 1px, transparent 1px)' },
  widget: {
    position: 'absolute', boxSizing: 'border-box', cursor: 'grab', touchAction: 'none', userSelect: 'none', overflow: 'visible',
    outline: '1px dashed rgba(0,0,0,.28)', outlineOffset: '-1px',
    ':hover': { outline: '1px solid #0f6cbd' },
    ':focus-visible': { outline: '2px solid #0f6cbd' },
  },
  // zIndex and opacity isolate the blending below, so they bring their own paper.
  chosen: { outline: '2px solid #0f6cbd !important', zIndex: 2, backgroundColor: '#e9e7e1' },
  clash: { outline: '2px solid #c50f1f !important' },
  moving: { cursor: 'grabbing', opacity: 0.85, backgroundColor: '#e9e7e1' },
  pic: { display: 'block', mixBlendMode: 'multiply', pointerEvents: 'none', maxWidth: 'none' },
  clip: { position: 'absolute', inset: 0, overflow: 'hidden' },
  wait: { position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#333', fontSize: '12px' },
  handle: { position: 'absolute', backgroundColor: '#0f6cbd', border: '2px solid #fff', borderRadius: '50%', width: '16px', height: '16px', boxSizing: 'border-box', touchAction: 'none' },
  // The reader's band: always the panel's foot, so it turns with it.
  foot: { position: 'absolute', borderTop: '1px solid #111', transformOrigin: '0 0', whiteSpace: 'nowrap', color: '#555', display: 'flex', alignItems: 'center', justifyContent: 'center', boxSizing: 'border-box' },
  muted: { color: tokens.colorNeutralForeground3 },
  two: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' },
  picks: { display: 'flex', flexDirection: 'column' },
  drop: { minWidth: '0' },
});

const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const newId = () => `w${Math.random().toString(36).slice(2, 10)}`;
const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
/** What a widget's picture depends on: anything but where it is. */
const look = ({ id, x, y, ...rest }) => JSON.stringify(rest);

/** The first free place for a w×h widget, shrinking it if there is none; null when the panel is full. */
function freePlace(widgets, w, h, grid) {
  for (const [tw, th] of [[w, h], [Math.min(w, 12), h], [Math.min(w, 12), Math.ceil(h / 2)], [8, 4], [MIN_W, MIN_H]]) {
    for (let y = 0; y + th <= grid.rows; y++) {
      for (let x = 0; x + tw <= grid.cols; x++) {
        const spot = { x, y, w: tw, h: th };
        if (!widgets.some((o) => overlaps(o, spot))) return spot;
      }
    }
  }
  return null;
}

/**
 * Design a sleep screen: drag, resize and restyle widgets drawn by the server with real data.
 * `start`: { designId } or { template } (or { copy: design }, or { add: widget, fresh } to put one in); without it, the design the reader uses.
 */
export default function SleepDesigner({ device, start, sources, onClose, onGallery }) {
  const s = useStyles();
  const api = useApi();
  const { ask, element: dialog } = useDialog();
  const [info, setInfo] = useState(null); // { catalog, templates, grid, on, designId, designs }
  const [doc, setDoc] = useState({ id: null, name: '', category: '' });
  const [widgets, setWidgets] = useState([]);
  const [rotation, setRotation] = useState(0);
  const [past, setPast] = useState([]); // { widgets, rotation }
  const [chosen, setChosen] = useState(null);
  const [pics, setPics] = useState({}); // look → PNG
  const [habits, setHabits] = useState([]);
  const [drag, setDrag] = useState(null);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [room, setRoom] = useState({ w: 420, h: 660 });
  const [fieldsOf, setFieldsOf] = useState({}); // sourceId → its fields
  const lastPic = useRef({}); // id → its latest picture, shown while a new one is drawn

  useEffect(() => {
    api(`devices/${device.id}/sleep-design`).then((r) => {
      setInfo(r);
      const saved = r.designs.find((d) => d.id === (start && !start.add ? start.designId : r.designId));
      const base = start?.fresh ? { widgets: [], name: 'Diseño nuevo' } : saved || start?.copy || r.templates.find((t) => t.name === start?.template) || r.templates[0];
      if (start?.add) {
        const free = freePlace(base.widgets, start.add.w, start.add.h, turnedGrid(r.grid, base.rotation || 0));
        // A hole too small to read anything in is no place: better at its size, on top.
        const spot = free && free.w * free.h >= start.add.w * start.add.h * 0.4 ? free : null;
        const id = newId();
        setWidgets([...base.widgets, { ...start.add, ...spot, id }]);
        setPast([{ widgets: base.widgets, rotation: base.rotation || 0 }]);
        setChosen(id);
      } else setWidgets(base.widgets);
      setRotation(base.rotation || 0);
      setDoc({ id: (!start?.fresh && saved?.id) || null, name: start?.copy ? `${base.name} (copia)`.slice(0, 60) : base.name, category: base.category || '' });
      setDirty(!saved || !!start?.add);
    }).catch((e) => setError(e.message));
  }, [api, device.id, start]);

  // The panel as big as the room allows.
  const watcher = useRef(null);
  const stage = useCallback((el) => {
    watcher.current?.disconnect();
    if (!el) return;
    const fit = () => setRoom({ w: el.clientWidth - 20, h: el.clientHeight - 20 });
    watcher.current = new ResizeObserver(fit);
    watcher.current.observe(el);
    fit();
  }, []);

  // Only the widgets whose look changed are drawn again; moving one asks for nothing.
  const missing = useMemo(() => widgets.filter((w) => !pics[look(w)]), [widgets, pics]);
  useEffect(() => {
    if (!missing.length || drag) return undefined;
    let alive = true;
    const t = setTimeout(async () => {
      setBusy(true);
      try {
        const r = await api(`devices/${device.id}/sleep-draft`, { method: 'POST', body: { widgets: missing } });
        if (!alive) return;
        setPics((p) => ({ ...p, ...Object.fromEntries(missing.map((w) => [look(w), r.pictures[w.id]])) }));
        if (r.habits.length) setHabits(r.habits);
        setError(null);
      } catch (e) {
        if (alive) setError(`No se pudo dibujar: ${e.message}`);
      } finally {
        if (alive) setBusy(false);
      }
    }, 250);
    return () => { alive = false; clearTimeout(t); setBusy(false); };
  }, [api, device.id, missing, drag]);

  const dataId = widgets.find((w) => w.id === chosen && w.type === 'data')?.sourceId;
  useEffect(() => {
    if (!dataId || fieldsOf[dataId]) return;
    api(`sources/${dataId}/fields`).catch((e) => ({ error: e.message, fields: [] })).then((r) => setFieldsOf((f) => ({ ...f, [dataId]: r })));
  }, [api, dataId, fieldsOf]);

  if (!info) {
    return (
      <Dialog open onOpenChange={(_, d) => !d.open && onClose(false)}>
        <DialogSurface>{error ? <Text>No se pudo abrir el diseñador: {error}</Text> : <Spinner label="Abriendo el diseñador…" />}</DialogSurface>
      </Dialog>
    );
  }

  const grid = turnedGrid(info.grid, rotation);
  const panel = panelSize(rotation);
  const origin = gridOrigin(info.grid, rotation);
  const scale = clamp(Math.min(room.w / panel.w, room.h / panel.h), 0.3, 1);
  const cell = grid.cell * scale;
  const kindOf = (w) => info.catalog.find((c) => c.type === w.type);
  const sel = widgets.find((w) => w.id === chosen);
  const clashes = new Set(widgets.filter((a) => widgets.some((b) => a !== b && overlaps(a, b))).map((w) => w.id));

  const change = (next, turned = rotation) => {
    setPast((p) => [...p.slice(-49), { widgets, rotation }]);
    setWidgets(next);
    setRotation(turned);
    setError(null);
    setDirty(true);
  };
  const patch = (id, p) => change(widgets.map((w) => (w.id === id ? { ...w, ...p } : w)));
  const undo = () => {
    if (!past.length) return;
    setWidgets(past[past.length - 1].widgets);
    setRotation(past[past.length - 1].rotation);
    setPast(past.slice(0, -1));
  };
  const rotate = (to) => {
    if (to === rotation) return;
    change(isWide(to) === isWide(rotation) ? widgets : reflow(widgets, info.grid, isWide(to), { w: MIN_W, h: MIN_H }), to);
  };
  const useTemplate = (t) => {
    const to = t.rotation || 0;
    // Same shape as now: keep the side the person chose.
    change(t.widgets.map((w) => ({ ...w, id: newId() })), isWide(to) === isWide(rotation) ? rotation : to);
    setChosen(null);
  };
  const place = (w) => {
    const spot = freePlace(widgets, w.w, w.h, grid);
    if (!spot) return setError('No queda espacio libre: achica o quita algún widget.');
    const id = newId();
    setError(null);
    change([...widgets, { ...w, ...spot, id }]);
    setChosen(id);
  };
  const add = (k, st = k.styles[0]) => place({ type: k.type, style: st.key, w: st.w || k.w, h: st.h || k.h, size: 'm', frame: 'none', header: true, ...(k.type === 'data' ? { sourceId: dataId || sources[0]?.id } : {}) });
  const remove = (id) => { change(widgets.filter((w) => w.id !== id)); setChosen(null); };

  // --- drag and resize: whole cells, kept inside the panel ---
  const moved = (w, mode, dx, dy) => (mode === 'move'
    ? { ...w, x: clamp(w.x + dx, 0, grid.cols - w.w), y: clamp(w.y + dy, 0, grid.rows - w.h) }
    : {
      ...w,
      w: mode === 'h' ? w.w : clamp(w.w + dx, MIN_W, grid.cols - w.x),
      h: mode === 'w' ? w.h : clamp(w.h + dy, MIN_H, grid.rows - w.y),
    });
  const grab = (e, w, mode) => {
    if (e.button) return;
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    setChosen(w.id);
    setDrag({ id: w.id, mode, px: e.clientX, py: e.clientY, from: w, before: widgets });
  };
  const moveDrag = (e) => {
    if (!drag) return;
    const next = moved(drag.from, drag.mode, Math.round((e.clientX - drag.px) / cell), Math.round((e.clientY - drag.py) / cell));
    setWidgets((l) => l.map((w) => (w.id === drag.id ? next : w)));
  };
  const endDrag = () => {
    if (!drag) return;
    const now = widgets.find((w) => w.id === drag.id);
    if (JSON.stringify(now) !== JSON.stringify(drag.from)) {
      setPast((p) => [...p.slice(-49), { widgets: drag.before, rotation }]);
      setDirty(true);
    }
    setDrag(null);
  };
  const dragProps = (w, mode) => ({ onPointerDown: (e) => grab(e, w, mode), onPointerMove: moveDrag, onPointerUp: endDrag, onPointerCancel: endDrag });
  const keys = (e, w) => {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (d) {
      e.preventDefault();
      patch(w.id, moved(w, e.shiftKey ? 'both' : 'move', ...d));
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault();
      remove(w.id);
    }
  };

  const inUse = info.on && !!doc.id && info.designId === doc.id;
  const save = async (use) => {
    setSaving(true);
    setError(null);
    try {
      const body = { name: doc.name.trim() || 'Mi diseño', category: doc.category.trim(), rotation, widgets };
      const saved = doc.id
        ? await api(`designs/${doc.id}`, { method: 'PATCH', body })
        : await api('designs', { method: 'POST', body });
      setDoc({ id: saved.id, name: saved.name, category: saved.category });
      setDirty(false);
      if (use) await api(`devices/${device.id}/sleep-use`, { method: 'POST', body: { designId: saved.id } });
      if (use || inUse) onClose(true);
      else onGallery();
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  };
  const leave = async (go) => {
    if (dirty && (past.length || doc.id) && !await ask({
      title: '¿Salir sin guardar?', body: 'Se pierden los cambios de este diseño.',
      actions: [{ label: 'Seguir editando', value: false }, { label: 'Salir sin guardar', appearance: 'primary' }],
    })) return;
    go();
  };
  const close = () => leave(() => onClose(false));
  const rename = (p) => { setDoc((d) => ({ ...d, ...p })); setDirty(true); };
  const categories = [...new Set(info.designs.map((d) => d.category).filter(Boolean))];

  const choice = (label, value, options, onPick) => (
    <Field label={label} size="small">
      <Dropdown className={s.drop} value={options.find((o) => o.key === value)?.label || ''} selectedOptions={[value]} onOptionSelect={(_, d) => onPick(d.optionValue)}>
        {options.map((o) => <Option key={o.key} value={o.key}>{o.label}</Option>)}
      </Dropdown>
    </Field>
  );

  return (
    <>
      <Dialog open onOpenChange={(_, d) => !d.open && close()}>
        <DialogSurface className={s.surface}>
          <div className={s.bar}>
            <DialogTitle>{doc.name || 'Diseño sin nombre'}</DialogTitle>
            {inUse && <Badge appearance="tint" color="success">En uso</Badge>}
            {busy && <Spinner size="tiny" label="Dibujando…" />}
            <span className={s.grow} />
            <Tooltip content="Deshacer" relationship="label"><Button appearance="subtle" icon={<ArrowUndo20Regular />} disabled={!past.length} onClick={undo} /></Tooltip>
            <Tooltip content="Traer los datos otra vez" relationship="label"><Button appearance="subtle" icon={<ArrowClockwise20Regular />} onClick={() => setPics({})} /></Tooltip>
            <Tooltip content="Mis diseños" relationship="label"><Button appearance="subtle" icon={<Library20Regular />} onClick={() => leave(onGallery)} /></Tooltip>
            <Menu>
              <MenuTrigger disableButtonEnhancement><Button icon={<LayoutColumnTwo20Regular />}>Plantillas</Button></MenuTrigger>
              <MenuPopover><MenuList>
                {info.templates.map((t) => <MenuItem key={t.name} onClick={() => useTemplate(t)}>{t.name}</MenuItem>)}
              </MenuList></MenuPopover>
            </Menu>
            <Menu>
              <MenuTrigger disableButtonEnhancement><Button icon={<Add20Regular />} disabled={widgets.length >= MAX_WIDGETS}>Añadir</Button></MenuTrigger>
              <MenuPopover><MenuList>
                {info.catalog.filter((k) => k.type !== 'data').map((k) => <MenuItem key={k.type} disabled={!!k.missing} secondaryContent={k.missing ? `Conecta ${k.missing}` : undefined} onClick={() => add(k)}>{k.label}</MenuItem>)}
                {info.catalog.filter((k) => k.type === 'data').map((k) => (
                  <MenuGroup key={k.type}>
                    <MenuGroupHeader>{sources.length ? 'Con tus datos' : 'Con tus datos (guarda uno primero)'}</MenuGroupHeader>
                    {k.styles.map((st) => <MenuItem key={st.key} disabled={!sources.length} onClick={() => add(k, st)}>{st.label}</MenuItem>)}
                  </MenuGroup>
                ))}
              </MenuList></MenuPopover>
            </Menu>
            {inUse
              ? <Button appearance="primary" icon={<Save20Regular />} disabled={saving || !widgets.length} onClick={() => save(false)}>Guardar</Button>
              : (
                <>
                  <Button icon={<Save20Regular />} disabled={saving || !widgets.length} onClick={() => save(false)}>Guardar</Button>
                  <Button appearance="primary" disabled={saving || !widgets.length} onClick={() => save(true)}>Guardar y usar</Button>
                </>
              )}
            <Tooltip content="Cerrar" relationship="label"><Button appearance="subtle" icon={<Dismiss20Regular />} onClick={close} /></Tooltip>
          </div>
          {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}

          <div className={s.body}>
            <div className={mergeClasses(s.stage, isWide(rotation) && s.stageWide)} ref={stage}>
              <div className={mergeClasses(s.panel, s.grid)} style={{ width: panel.w * scale, height: panel.h * scale, backgroundSize: `${cell}px ${cell}px` }}
                onPointerDown={() => setChosen(null)}>
                {widgets.map((w) => {
                  const pic = pics[look(w)];
                  if (pic) lastPic.current[w.id] = { src: pic, w: w.w, h: w.h };
                  const shown = lastPic.current[w.id];
                  const active = w.id === chosen;
                  return (
                    <div key={w.id} role="button" tabIndex={0} aria-pressed={active} data-widget={w.type}
                      aria-label={`${w.title || kindOf(w)?.label}. Flechas para mover, Mayús y flechas para cambiar el tamaño`}
                      className={mergeClasses(s.widget, active && s.chosen, clashes.has(w.id) && s.clash, drag?.id === w.id && s.moving)}
                      style={{ left: origin.x * scale + w.x * cell, top: origin.y * scale + w.y * cell, width: w.w * cell, height: w.h * cell }}
                      onFocus={() => setChosen(w.id)} onKeyDown={(e) => keys(e, w)} {...dragProps(w, 'move')}>
                      <div className={s.clip}>
                        {shown && <img className={s.pic} src={shown.src} alt="" draggable={false} width={shown.w * cell} height={shown.h * cell} />}
                      </div>
                      {!shown && <div className={s.wait}>{kindOf(w)?.label}…</div>}
                      {active && (
                        <>
                          <span className={s.handle} data-handle="w" style={{ right: 0, top: '50%', marginTop: -8, cursor: 'ew-resize' }} {...dragProps(w, 'w')} />
                          <span className={s.handle} data-handle="h" style={{ bottom: 0, left: '50%', marginLeft: -8, cursor: 'ns-resize' }} {...dragProps(w, 'h')} />
                          <span className={s.handle} data-handle="both" style={{ right: 0, bottom: 0, cursor: 'nwse-resize' }} {...dragProps(w, 'both')} />
                        </>
                      )}
                    </div>
                  );
                })}
                <div className={s.foot} style={{
                  width: 480 * scale, height: 34 * scale, fontSize: 16 * scale, transform: `rotate(${rotation}deg)`,
                  left: { 0: 0, 90: 34, 180: 480, 270: 766 }[rotation] * scale, top: { 0: 766, 90: 0, 180: 34, 270: 480 }[rotation] * scale,
                }}>Synced · batería (lo pone el lector)</div>
              </div>
            </div>

            <div className={s.side}>
              {clashes.size > 0 && <MessageBar intent="warning"><MessageBarBody>Los widgets en rojo se tapan entre sí.</MessageBarBody></MessageBar>}
              {sel ? (
                <>
                  <div className={s.bar}>
                    <Text weight="semibold" className={s.grow}>{kindOf(sel)?.label}</Text>
                    <Tooltip content="Duplicar" relationship="label"><Button size="small" appearance="subtle" icon={<Copy20Regular />} disabled={widgets.length >= MAX_WIDGETS} onClick={() => place(sel)} /></Tooltip>
                    <Tooltip content="Quitar" relationship="label"><Button size="small" appearance="subtle" icon={<Delete20Regular />} onClick={() => remove(sel.id)} /></Tooltip>
                  </div>
                  {kindOf(sel)?.styles.length > 1 && choice('Cómo se muestra', sel.style, kindOf(sel).styles, (v) => patch(sel.id, { style: v }))}
                  <div className={s.two}>
                    {choice('Letra', sel.size || 'm', [{ key: 's', label: 'Pequeña' }, { key: 'm', label: 'Mediana' }, { key: 'l', label: 'Grande' }], (v) => patch(sel.id, { size: v }))}
                    {choice('Fondo', sel.frame || 'none', [{ key: 'none', label: 'Sin marco' }, { key: 'box', label: 'Con marco' }, { key: 'dark', label: 'Negro' }], (v) => patch(sel.id, { frame: v }))}
                  </div>
                  <Switch label="Mostrar título" checked={sel.header !== false} onChange={(_, d) => patch(sel.id, { header: d.checked })} />
                  {sel.header !== false && (
                    <Field label="Título" size="small"><Input maxLength={60} placeholder={sources.find((x) => x.id === sel.sourceId)?.name || kindOf(sel)?.title} value={sel.title || ''} onChange={(_, d) => patch(sel.id, { title: d.value || undefined })} /></Field>
                  )}
                  {sel.type === 'agenda' && choice('Días en la lista', String(sel.days || 1), [{ key: '1', label: 'Hoy' }, { key: '2', label: 'Hoy y mañana' }, { key: '3', label: '3 días' }], (v) => patch(sel.id, { days: Number(v) }))}
                  {sel.type === 'habits' && habits.length > 1 && (
                    <Field label="Qué hábitos" size="small">
                      <div className={s.picks}>
                        {habits.map((h) => (
                          <Checkbox key={h} label={h} checked={!sel.pick || sel.pick.includes(h)} onChange={(_, d) => {
                            const on = habits.filter((x) => (x === h ? d.checked : !sel.pick || sel.pick.includes(x)));
                            if (on.length) patch(sel.id, { pick: on.length === habits.length ? undefined : on });
                          }} />
                        ))}
                      </div>
                    </Field>
                  )}
                  {sel.type === 'text' && <Field label="Texto" size="small"><Textarea rows={5} maxLength={2000} value={sel.body || ''} onChange={(_, d) => patch(sel.id, { body: d.value || undefined })} /></Field>}
                  {sel.type === 'data' && (sources.length
                    ? choice('Dato', sel.sourceId || '', sources.map((x) => ({ key: x.id, label: x.name })), (v) => patch(sel.id, { sourceId: v, labelField: undefined, valueField: undefined, goalField: undefined, columns: undefined }))
                    : <Text size={200}>Primero añade un dato en Lectores → Datos.</Text>)}
                  {sel.type === 'data' && <DataFields w={sel} info={fieldsOf[sel.sourceId]} onPatch={(p) => patch(sel.id, p)} />}
                  <Text size={200} className={s.muted}>{sel.w * grid.cell} × {sel.h * grid.cell} px. Lo que no cabe se corta: agranda el widget o usa letra más pequeña.</Text>
                </>
              ) : (
                <>
                  <Field label="Nombre del diseño" size="small"><Input maxLength={60} value={doc.name} onChange={(_, d) => rename({ name: d.value })} /></Field>
                  <CategoryInput value={doc.category} known={categories} onChange={(category) => rename({ category })} />
                  {choice('Orientación', String(rotation), ORIENTATIONS.map((o) => ({ key: String(o.value), label: o.label })), (v) => rotate(Number(v)))}
                  {inUse && <Text size={200} className={s.muted}>«{device.name}» usa este diseño: al guardar, cambia en su próximo despertar.</Text>}
                  <Text weight="semibold">Arrastra los widgets</Text>
                  <Text size={200} className={s.muted}>
                    Toca uno para cambiar su estilo, y tira de los puntos azules para cambiar su tamaño. Cada widget sale con tus datos de ahora, tal como lo dibujará el lector.
                  </Text>
                  <Text size={200} className={s.muted}>Con el teclado: flechas para mover, Mayús + flechas para el tamaño y Supr para quitar.</Text>
                </>
              )}
            </div>
          </div>
        </DialogSurface>
      </Dialog>
      {dialog}
    </>
  );
}
