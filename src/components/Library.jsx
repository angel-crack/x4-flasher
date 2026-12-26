import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge, Button, Input, Menu, MenuDivider, MenuItem, MenuList, MenuPopover, MenuTrigger, MessageBar, MessageBarActions, MessageBarBody,
  ProgressBar, Spinner, Tab, TabList, Text, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import {
  ArrowDownload20Regular, ArrowUpload20Regular, BookOpen24Regular, Delete20Regular, Edit20Regular, MoreHorizontal20Regular, Search20Regular,
  TabletSpeaker20Regular,
} from '@fluentui/react-icons';
import CatalogAccess from './CatalogAccess.jsx';
import FormDialog from './FormDialog.jsx';
import Section from './Section.jsx';
import { day, fmtBytes, time } from '../lib/format.js';

const useStyles = makeStyles({
  drop: { display: 'flex', flexDirection: 'column', gap: '14px', borderRadius: tokens.borderRadiusLarge, outlineOffset: '8px' },
  over: { outline: `2px dashed ${tokens.colorBrandStroke1}` },
  bar: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap', justifyContent: 'space-between' },
  search: { minWidth: '200px', flex: '0 1 260px' },
  tabs: { flexWrap: 'wrap', maxWidth: '100%' },
  book: { display: 'flex', gap: '14px', padding: '14px 0', borderTop: `1px solid ${tokens.colorNeutralStroke2}` },
  cover: {
    width: '60px', height: '90px', flexShrink: 0, objectFit: 'cover', borderRadius: tokens.borderRadiusSmall, backgroundColor: tokens.colorNeutralStroke2,
    display: 'grid', placeItems: 'center', color: tokens.colorNeutralForeground3,
  },
  main: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '6px' },
  head: { display: 'flex', gap: '8px', alignItems: 'flex-start' },
  title: { flex: 1, minWidth: 0, overflowWrap: 'anywhere' },
  muted: { color: tokens.colorNeutralForeground3 },
  facts: { display: 'flex', columnGap: '14px', rowGap: '4px', flexWrap: 'wrap', alignItems: 'center', color: tokens.colorNeutralForeground3 },
  tag: { whiteSpace: 'nowrap', flexShrink: 0 },
});

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const fold = (t) => (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

/** The books kept in the cloud and the ones only on the reader, with what has been read of each. */
export default function Library({ api, ask, reading }) {
  const s = useStyles();
  const [lib, setLib] = useState(null);
  const [error, setError] = useState(null);
  const [notes, setNotes] = useState([]); // what happened to each upload that failed
  const [sending, setSending] = useState(null); // { name, at, of }
  const [filter, setFilter] = useState('all');
  const [query, setQuery] = useState('');
  const [edit, setEdit] = useState(null);
  const [over, setOver] = useState(false);
  const picker = useRef(null);

  const load = useCallback(() => api('library').then((d) => { setLib(d); setError(null); }, (e) => setError(e.message)), [api]);
  useEffect(() => { load(); }, [load]);

  const upload = async (list) => {
    const files = [...list];
    if (!files.length || sending) return;
    const bad = [];
    for (const [i, file] of files.entries()) {
      setSending({ name: file.name, at: i + 1, of: files.length });
      try {
        if (!/\.epub$/i.test(file.name)) throw new Error('Solo se admiten archivos EPUB.');
        if (file.size > lib.maxFileBytes) throw new Error(`Pasa de ${fmtBytes(lib.maxFileBytes)}.`);
        await api('library', { method: 'POST', file });
      } catch (e) { bad.push(`${file.name}: ${e.message}`); }
    }
    setNotes(bad);
    setSending(null);
    await load();
  };
  const act = async (fn) => { try { await fn(); await load(); } catch (e) { setError(e.message); } };
  const patch = (b, body) => act(() => api(`library/${b.id}`, { method: 'PATCH', body }));
  const remove = async (b) => {
    if (!await ask({
      title: `¿Eliminar «${b.title}» de la nube?`, body: 'Se borra el archivo guardado aquí. La copia del lector y tus métricas de lectura se quedan.',
      actions: [{ label: 'Cancelar', value: false }, { label: 'Eliminar', appearance: 'primary' }],
    })) return;
    act(() => api(`library/${b.id}`, { method: 'DELETE' }));
  };
  const download = (b) => act(async () => {
    const url = URL.createObjectURL(await api(`library/${b.id}/file`, { blob: true }));
    const a = Object.assign(document.createElement('a'), { href: url, download: `${b.title.replace(/[\\/:*?"<>|]/g, ' ').trim()}.epub` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  });

  if (!lib) return error
    ? <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody><MessageBarActions><Button size="small" onClick={load}>Reintentar</Button></MessageBarActions></MessageBar>
    : <Spinner size="tiny" label="Cargando tu biblioteca…" />;

  // The reader names a file by its content, so sessions and books meet on `doc`.
  const stats = new Map(reading.map((r) => [r.id, r]));
  const kept = new Set(lib.books.map((b) => b.doc));
  const all = [
    ...lib.books.map((b) => ({ ...b, read: stats.get(b.doc) })),
    ...reading.filter((r) => !kept.has(r.id)).map((r) => ({ id: `r-${r.id}`, title: r.title || 'Sin título', author: r.author, read: r, readerOnly: true })),
  ].sort((a, b) => Math.max((b.read?.last || 0) * 1000, Date.parse(b.addedAt) || 0) - Math.max((a.read?.last || 0) * 1000, Date.parse(a.addedAt) || 0));
  const done = (b) => b.read?.pct >= 99;
  const shelves = [...new Set(lib.books.map((b) => b.shelf).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'es'));
  const groups = [
    ['all', 'Todos', () => true], ['queued', 'Para el lector', (b) => b.queued], ['reading', 'Leyendo', (b) => b.read && !done(b)], ['done', 'Terminados', done],
    ...shelves.map((x) => [`shelf:${x}`, x, (b) => b.shelf === x]),
  ].map(([key, label, test]) => ({ key, label, books: all.filter(test) })).filter((g) => g.key === 'all' || g.books.length);
  const group = groups.find((g) => g.key === filter) || groups[0];
  const words = fold(query).split(/\s+/).filter(Boolean);
  const shown = group.books.filter((b) => words.every((w) => fold(`${b.title} ${b.author} ${b.shelf || ''}`).includes(w)));

  return (
    <>
      <Section icon={<BookOpen24Regular />} title="Tu biblioteca"
        description={`${plural(lib.books.length, 'libro', 'libros')} en la nube · ${fmtBytes(lib.usedBytes)} de ${fmtBytes(lib.maxBytes)}`}
        action={<Button appearance="primary" style={{ whiteSpace: 'nowrap' }} icon={<ArrowUpload20Regular />} disabled={!!sending} onClick={() => picker.current.click()}>Subir libros</Button>}>
        <input ref={picker} type="file" accept=".epub,application/epub+zip" multiple hidden aria-label="Elegir archivos EPUB" onChange={(e) => { upload(e.target.files); e.target.value = ''; }} />
        <div className={mergeClasses(s.drop, over && s.over)}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false); }}
          onDrop={(e) => { e.preventDefault(); setOver(false); upload(e.dataTransfer.files); }}>
          {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
          {notes.length > 0 && (
            <MessageBar intent="warning" layout="multiline">
              <MessageBarBody>{notes.map((n) => <div key={n}>{n}</div>)}</MessageBarBody>
              <MessageBarActions><Button size="small" onClick={() => setNotes([])}>Entendido</Button></MessageBarActions>
            </MessageBar>
          )}
          {sending && <Spinner size="tiny" labelPosition="after" label={`Subiendo ${sending.at} de ${sending.of}: ${sending.name}`} />}
          {all.length === 0 ? <Text className={s.muted}>Arrastra aquí tus EPUB o pulsa «Subir libros». Solo tú puedes verlos.</Text> : (
            <>
              <div className={s.bar}>
                <TabList className={s.tabs} size="small" selectedValue={group.key} onTabSelect={(_, d) => setFilter(d.value)} aria-label="Estantes">
                  {groups.map((g) => <Tab key={g.key} value={g.key}>{g.label} {g.books.length}</Tab>)}
                </TabList>
                <Input className={s.search} type="search" contentBefore={<Search20Regular />} placeholder="Buscar título o autor" aria-label="Buscar en tu biblioteca" value={query} onChange={(_, d) => setQuery(d.value)} />
              </div>
              <div>
                {!shown.length && <Text className={s.muted}>Ningún libro coincide.</Text>}
                {shown.map((b) => (
                  <article key={b.id} className={s.book} data-book={b.title}>
                    {b.thumb ? <img className={s.cover} src={b.thumb} alt="" /> : <span className={s.cover}><BookOpen24Regular /></span>}
                    <div className={s.main}>
                      <div className={s.head}>
                        <div className={s.title}><Text weight="semibold" size={400}>{b.title}</Text>{b.author && <><br /><Text className={s.muted}>{b.author}</Text></>}</div>
                        {!b.readerOnly && (
                          <Menu>
                            <MenuTrigger disableButtonEnhancement><Button appearance="subtle" icon={<MoreHorizontal20Regular />} aria-label={`Opciones de ${b.title}`} /></MenuTrigger>
                            <MenuPopover><MenuList>
                              <MenuItem icon={<TabletSpeaker20Regular />} onClick={() => patch(b, { queued: !b.queued })}>{b.queued ? 'Quitar de «Para el lector»' : 'Poner en «Para el lector»'}</MenuItem>
                              <MenuItem icon={<Edit20Regular />} onClick={() => setEdit(b)}>Editar datos y estante</MenuItem>
                              <MenuItem icon={<ArrowDownload20Regular />} onClick={() => download(b)}>Descargar EPUB</MenuItem>
                              <MenuDivider />
                              <MenuItem icon={<Delete20Regular />} onClick={() => remove(b)}>Eliminar de la nube</MenuItem>
                            </MenuList></MenuPopover>
                          </Menu>
                        )}
                      </div>
                      {b.read && <ProgressBar value={b.read.pct / 100} thickness="large" aria-label={`Avance de ${b.title}`} />}
                      <Text size={200} className={s.facts}>
                        {b.queued && <Badge className={s.tag} appearance="tint" color="brand">Para el lector</Badge>}
                        {b.readerOnly && <Badge className={s.tag} appearance="tint" color="informative">Solo en el lector</Badge>}
                        {b.shelf && <Badge className={s.tag} appearance="outline" color="informative">{b.shelf}</Badge>}
                        {b.read ? (
                          <>
                            <span>{done(b) ? 'Terminado' : `${b.read.pct} %`}</span>
                            <span>{time(b.read.minutes)} en {plural(b.read.days, 'día', 'días')}</span>
                            {b.read.pagesPerHour > 0 && <span>{b.read.pagesPerHour} páginas por hora</span>}
                            {b.read.leftMinutes > 0 && <span>faltan unas {time(b.read.leftMinutes)}</span>}
                            <span>última vez: {day(b.read.last * 1000)}</span>
                          </>
                        ) : <span>Sin empezar</span>}
                        {b.downloadedAt && <span>descargado el {day(b.downloadedAt)}</span>}
                        {b.size && <span>{fmtBytes(b.size)}</span>}
                      </Text>
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}
        </div>
      </Section>
      <CatalogAccess api={api} ask={ask} catalog={lib.catalog} onChanged={load} />
      <FormDialog open={!!edit} title="Editar libro" initial={edit && { title: edit.title, author: edit.author, shelf: edit.shelf }}
        fields={[
          { key: 'title', label: 'Título', required: true }, { key: 'author', label: 'Autor' },
          { key: 'shelf', label: 'Estante', type: 'suggest', options: shelves, maxLength: 40, placeholder: 'Novela, Trabajo, Por leer…', hint: 'En el lector, cada estante es una carpeta del catálogo.' },
        ]}
        onSubmit={async (v) => { await api(`library/${edit.id}`, { method: 'PATCH', body: { title: v.title, author: v.author || '', shelf: v.shelf || '' } }); await load(); }}
        onClose={() => setEdit(null)} />
    </>
  );
}
