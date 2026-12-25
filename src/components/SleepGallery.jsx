import { useCallback, useEffect, useId, useState } from 'react';
import {
  Badge, Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Field, Input, Menu, MenuItem, MenuList,
  MenuPopover, MenuTrigger, MessageBar, MessageBarBody, Spinner, Text, ToggleButton, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import { Copy20Regular, Delete20Regular, Dismiss20Regular, Edit20Regular, MoreHorizontal20Regular, Tag20Regular } from '@fluentui/react-icons';
import { useApi } from '../auth.jsx';
import { ORIENTATIONS, isWide, panelSize } from '../lib/orientation.js';
import { useDialog } from './useDialog.jsx';

const IDEAS = ['Trabajo', 'Casa', 'Fin de semana', 'Viaje', 'Lectura'];
const NONE = 'Sin categoría';

const useStyles = makeStyles({
  surface: { maxWidth: '1080px', width: '96vw', maxHeight: '96vh', padding: '16px', display: 'flex', flexDirection: 'column', gap: '12px', boxSizing: 'border-box' },
  bar: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' },
  grow: { flex: 1 },
  scroll: { overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '18px', paddingRight: '6px' },
  group: { display: 'flex', flexDirection: 'column', gap: '8px' },
  cards: { display: 'grid', alignItems: 'start', gridTemplateColumns: 'repeat(auto-fill, minmax(168px, 1fr))', gap: '14px' },
  card: { display: 'flex', flexDirection: 'column', gap: '8px', padding: '10px', borderRadius: '8px', border: `1px solid ${tokens.colorNeutralStroke2}`, minWidth: 0 },
  wide: { gridColumn: 'span 2', '@media (max-width: 480px)': { gridColumn: 'span 1' } },
  used: { border: `1px solid ${tokens.colorBrandStroke1}` },
  paper: { display: 'block', width: '100%', padding: 0, border: 'none', borderRadius: '3px', overflow: 'hidden', backgroundColor: '#e9e7e1', cursor: 'pointer' },
  img: { display: 'block', width: '100%', height: '100%', mixBlendMode: 'multiply' },
  name: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1, minWidth: 0 },
  line: { display: 'flex', gap: '6px', alignItems: 'center', minWidth: 0 },
  muted: { color: tokens.colorNeutralForeground3 },
  form: { display: 'flex', flexDirection: 'column', gap: '12px' },
});

/** A category: one of those in use, a suggestion, or anything typed. */
export function CategoryInput({ value, known, onChange }) {
  const id = useId();
  return (
    <Field label="Categoría" size="small">
      <Input list={id} maxLength={40} placeholder="Trabajo, Casa, Viaje…" value={value} onChange={(_, d) => onChange(d.value)} />
      <datalist id={id}>{[...new Set([...known, ...IDEAS])].map((c) => <option key={c} value={c} />)}</datalist>
    </Field>
  );
}

/** The saved designs, by category: use one on the reader, edit, copy, sort or delete them. */
export default function SleepGallery({ device, onEdit, onChanged, onClose }) {
  const s = useStyles();
  const api = useApi();
  const { ask, element: dialog } = useDialog();
  const [info, setInfo] = useState(null);
  const [pics, setPics] = useState({ designs: {}, templates: {} });
  const [filter, setFilter] = useState(null); // category, or null = all
  const [naming, setNaming] = useState(null); // the design whose name and category are being edited
  const [busy, setBusy] = useState(null);
  const [note, setNote] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try { setInfo(await api(`devices/${device.id}/sleep-design`)); } catch (e) { setError(e.message); }
  }, [api, device.id]);
  useEffect(() => {
    load();
    api(`devices/${device.id}/sleep-gallery`, { method: 'POST' }).then(setPics).catch((e) => setError(`Sin miniaturas: ${e.message}`));
  }, [api, device.id, load]);

  const run = async (key, work) => {
    setBusy(key);
    setError(null);
    setNote(null);
    try { await work(); await load(); } catch (e) { setError(e.message); }
    setBusy(null);
  };
  const use = (d) => run(d?.id || 'auto', async () => {
    await api(`devices/${device.id}/sleep-use`, { method: 'POST', body: { designId: d?.id || null } });
    setNote(d ? `«${d.name}» saldrá en ${device.name} en su próximo despertar.` : `${device.name} vuelve a la pantalla automática en su próximo despertar.`);
    onChanged();
  });
  const remove = async (d) => {
    if (!await ask({
      title: `¿Borrar «${d.name}»?`, body: 'Se borra para siempre de tus diseños.',
      actions: [{ label: 'Cancelar', value: false }, { label: 'Borrar', appearance: 'primary' }],
    })) return;
    run(d.id, () => api(`designs/${d.id}`, { method: 'DELETE' }));
  };
  const saveName = () => run(naming.id, async () => {
    await api(`designs/${naming.id}`, { method: 'PATCH', body: { name: naming.name.trim(), category: naming.category.trim() } });
    setNaming(null);
  });

  const designs = info?.designs || [];
  const categories = [...new Set(designs.map((d) => d.category).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'es'));
  const groups = [...categories, ''].map((c) => [c, designs.filter((d) => d.category === c)])
    .filter(([c, l]) => l.length && (filter === null || filter === c));
  const paper = (src, label, onClick, rotation = 0) => (
    <button type="button" className={s.paper} style={{ aspectRatio: `${panelSize(rotation).w} / ${panelSize(rotation).h}` }} onClick={onClick} aria-label={label}>{src && <img className={s.img} src={src} alt="" />}</button>
  );

  return (
    <>
      <Dialog open onOpenChange={(_, d) => !d.open && onClose()}>
        <DialogSurface className={s.surface}>
          <div className={s.bar}>
            <DialogTitle>Mis diseños · {device.name}</DialogTitle>
            <span className={s.grow} />
            {info?.on && <Button size="small" appearance="subtle" disabled={!!busy} onClick={() => use(null)}>Usar la pantalla automática</Button>}
            <Button appearance="subtle" icon={<Dismiss20Regular />} aria-label="Cerrar" onClick={onClose} />
          </div>
          {categories.length > 0 && (
            <div className={s.bar}>
              <ToggleButton size="small" shape="circular" checked={filter === null} onClick={() => setFilter(null)}>Todos</ToggleButton>
              {[...categories, ...(designs.some((d) => !d.category) ? [''] : [])].map((c) => (
                <ToggleButton key={c} size="small" shape="circular" checked={filter === c} onClick={() => setFilter(filter === c ? null : c)}>{c || NONE}</ToggleButton>
              ))}
            </div>
          )}
          {note && <MessageBar intent="success"><MessageBarBody>{note}</MessageBarBody></MessageBar>}
          {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
          <div className={s.scroll}>
            {!info && !error && <Spinner label="Trayendo tus diseños…" />}
            {info && !designs.length && <Text className={s.muted}>Todavía no has guardado ninguno. Empieza con una plantilla.</Text>}
            {/* A filter whose last design was moved or deleted shows nothing: offer the way back. */}
            {info && designs.length > 0 && !groups.length && <div><Button size="small" onClick={() => setFilter(null)}>Ver todos</Button></div>}
            {groups.map(([c, list]) => (
              <section key={c} className={s.group}>
                {categories.length > 0 && <Text weight="semibold">{c || NONE}</Text>}
                <div className={s.cards}>
                  {list.map((d) => {
                    const used = info.on && info.designId === d.id;
                    return (
                      <div key={d.id} className={mergeClasses(s.card, isWide(d.rotation) && s.wide, used && s.used)} data-design={d.name}>
                        {paper(pics.designs[d.id], `Editar ${d.name}`, () => onEdit({ designId: d.id }), d.rotation)}
                        <div className={s.line}>
                          <Text weight="semibold" className={s.name} title={d.name}>{d.name}</Text>
                          <Menu>
                            <MenuTrigger disableButtonEnhancement><Button size="small" appearance="subtle" icon={<MoreHorizontal20Regular />} aria-label={`Más opciones de ${d.name}`} /></MenuTrigger>
                            <MenuPopover><MenuList>
                              <MenuItem icon={<Edit20Regular />} onClick={() => onEdit({ designId: d.id })}>Editar</MenuItem>
                              <MenuItem icon={<Tag20Regular />} onClick={() => setNaming({ id: d.id, name: d.name, category: d.category })}>Nombre y categoría</MenuItem>
                              <MenuItem icon={<Copy20Regular />} onClick={() => onEdit({ copy: d })}>Hacer una copia</MenuItem>
                              <MenuItem icon={<Delete20Regular />} disabled={used} onClick={() => remove(d)}>Borrar</MenuItem>
                            </MenuList></MenuPopover>
                          </Menu>
                        </div>
                        {d.rotation > 0 && <Text size={200} className={s.muted}>{ORIENTATIONS.find((o) => o.value === d.rotation)?.label}</Text>}
                        {used ? <Badge appearance="tint" color="success">En uso</Badge>
                          : <Button size="small" disabled={!!busy} onClick={() => use(d)}>{busy === d.id ? 'Un momento…' : 'Usar'}</Button>}
                      </div>
                    );
                  })}
                </div>
              </section>
            ))}
            {info && filter === null && (
              <section className={s.group}>
                <Text weight="semibold">Nuevo desde una plantilla</Text>
                <div className={s.cards}>
                  {info.templates.map((t) => (
                    <div key={t.name} className={mergeClasses(s.card, isWide(t.rotation) && s.wide)}>
                      {paper(pics.templates[t.name], `Empezar con ${t.name}`, () => onEdit({ template: t.name }), t.rotation)}
                      <Text weight="semibold" className={s.name}>{t.name}</Text>
                      <Button size="small" onClick={() => onEdit({ template: t.name })}>Empezar con esta</Button>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </div>
        </DialogSurface>
      </Dialog>
      {naming && (
        <Dialog open onOpenChange={(_, d) => !d.open && setNaming(null)}>
          <DialogSurface style={{ maxWidth: 420 }}>
            <DialogBody>
              <DialogTitle>Nombre y categoría</DialogTitle>
              <DialogContent className={s.form}>
                <Field label="Nombre" size="small"><Input maxLength={60} value={naming.name} onChange={(_, d) => setNaming((n) => ({ ...n, name: d.value }))} /></Field>
                <CategoryInput value={naming.category} known={categories} onChange={(category) => setNaming((n) => ({ ...n, category }))} />
              </DialogContent>
              <DialogActions>
                <Button onClick={() => setNaming(null)}>Cancelar</Button>
                <Button appearance="primary" disabled={!naming.name.trim() || !!busy} onClick={saveName}>Guardar</Button>
              </DialogActions>
            </DialogBody>
          </DialogSurface>
        </Dialog>
      )}
      {dialog}
    </>
  );
}
