import { useEffect, useState } from 'react';
import {
  Badge, Button, Checkbox, Dropdown, Field, Input, MessageBar, MessageBarBody, Option, Spinner, Tab, TabList, Text, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import { ChevronDown20Regular, ChevronRight20Regular, Library24Regular, Search20Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';
import { sayValue } from '../lib/format.js';

const useStyles = makeStyles({
  bar: { display: 'flex', gap: '8px', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' },
  tabs: { flexWrap: 'wrap', maxWidth: '100%' },
  search: { flex: '0 1 280px', minWidth: '200px' },
  group: { marginTop: '14px', marginBottom: '2px', color: tokens.colorNeutralForeground3 },
  item: { borderTop: `1px solid ${tokens.colorNeutralStroke2}` },
  head: {
    width: '100%', display: 'flex', gap: '10px', alignItems: 'flex-start', padding: '12px 0', textAlign: 'left', font: 'inherit', color: 'inherit',
    background: 'none', border: 'none', cursor: 'pointer', ':focus-visible': { outline: `2px solid ${tokens.colorStrokeFocus2}` },
  },
  main: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '2px' },
  muted: { color: tokens.colorNeutralForeground3 },
  tag: { whiteSpace: 'nowrap', flexShrink: 0 },
  body: { display: 'flex', flexDirection: 'column', gap: '16px', padding: '4px 0 20px 30px', '@media (max-width: 640px)': { paddingLeft: 0 } },
  fields: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', columnGap: '12px' },
  row: { display: 'flex', gap: '12px', alignItems: 'flex-end', flexWrap: 'wrap' },
  grow: { flex: '1 1 220px', maxWidth: '360px' },
  scroll: { overflowX: 'auto', borderRadius: tokens.borderRadiusMedium, border: `1px solid ${tokens.colorNeutralStroke2}` },
  table: { borderCollapse: 'collapse', width: '100%', fontSize: tokens.fontSizeBase200 },
  cell: { padding: '6px 12px', textAlign: 'left', whiteSpace: 'nowrap', maxWidth: '320px', overflow: 'hidden', textOverflow: 'ellipsis', borderBottom: `1px solid ${tokens.colorNeutralStroke3}` },
  num: { textAlign: 'right', fontVariantNumeric: 'tabular-nums' },
  th: { color: tokens.colorNeutralForeground3, fontWeight: tokens.fontWeightRegular },
});

const TYPE = { text: 'texto', number: 'número', money: 'dinero', percent: 'porcentaje', minutes: 'duración', date: 'fecha', datetime: 'fecha y hora', boolean: 'sí o no' };
const isNumber = (t) => ['number', 'money', 'percent', 'minutes'].includes(t);
const fold = (t) => (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

/** One dataset opened: its fields, your data right now, and keeping it. */
function Dataset({ api, app, d, onSaved }) {
  const s = useStyles();
  const [fields, setFields] = useState(d.fields.slice(0, 4).map((f) => f.key)); // apps list the ones that matter first
  const [params, setParams] = useState(Object.fromEntries(d.params.map((p) => [p.key, p.default])));
  const [name, setName] = useState(d.name);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const asked = JSON.stringify(params);

  useEffect(() => {
    let stale = false;
    const t = setTimeout(() => {
      api(`apps/${app.key}/catalog/${d.id}/preview`, { method: 'POST', body: { params: JSON.parse(asked) } })
        .catch((e) => ({ error: e.message })).then((r) => { if (!stale) setData(r); });
    }, 300);
    return () => { stale = true; clearTimeout(t); };
  }, [api, app.key, d.id, asked]);

  const save = async () => {
    setBusy(true);
    try {
      await api(`apps/${app.key}/catalog/${d.id}/save`, { method: 'POST', body: { name: name.trim(), fields, params } });
      setError(null);
      await onSaved(name.trim());
    } catch (e) { setError(e.message); }
    setBusy(false);
  };
  const shown = d.fields.filter((f) => fields.includes(f.key));

  return (
    <div className={s.body}>
      <div>
        <Text weight="semibold">Qué trae</Text>
        <div className={s.fields}>
          {d.fields.map((f) => (
            <Checkbox key={f.key} checked={fields.includes(f.key)} onChange={(_, x) => setFields(x.checked ? [...fields, f.key] : fields.filter((k) => k !== f.key))}
              label={<>{f.label}<br /><Text size={200} className={s.muted}>{f.description || TYPE[f.type] || f.type}</Text></>} />
          ))}
        </div>
      </div>
      {d.params.length > 0 && (
        <div className={s.row}>
          {d.params.map((p) => (
            <Field key={p.key} label={p.label}>
              {p.type === 'choice' ? (
                <Dropdown value={p.options.find((o) => o.value === params[p.key])?.label || ''} selectedOptions={[String(params[p.key])]} onOptionSelect={(_, x) => setParams({ ...params, [p.key]: x.optionValue })}>
                  {p.options.map((o) => <Option key={o.value} value={o.value}>{o.label}</Option>)}
                </Dropdown>
              ) : <Input type="number" min={p.min} max={p.max} value={String(params[p.key])} style={{ width: 100 }} onChange={(_, x) => setParams({ ...params, [p.key]: x.value === '' ? '' : Number(x.value) })} />}
            </Field>
          ))}
        </div>
      )}
      <div>
        <Text weight="semibold">Tus datos ahora</Text>
        {!data ? <Spinner size="tiny" labelPosition="after" label="Pidiendo…" style={{ justifyContent: 'flex-start' }} />
          : data.error ? <MessageBar intent="error"><MessageBarBody>{data.error}</MessageBarBody></MessageBar>
            : !data.items.length ? <div><Text className={s.muted}>Nada por ahora.</Text></div>
              : (
                <div className={s.scroll} tabIndex={0} role="region" aria-label={`Muestra de ${d.name}`}>
                  <table className={s.table}>
                    <thead><tr>{shown.map((f) => <th key={f.key} className={mergeClasses(s.cell, s.th, isNumber(f.type) && s.num)}>{f.label}</th>)}</tr></thead>
                    <tbody>{data.items.slice(0, 5).map((x, i) => (
                      <tr key={i}>{shown.map((f) => <td key={f.key} className={mergeClasses(s.cell, isNumber(f.type) && s.num)}>{sayValue(x[f.key], f.type)}</td>)}</tr>
                    ))}</tbody>
                  </table>
                </div>
              )}
        {data?.total > 5 && <Text size={200} className={s.muted}>5 de {data.total}</Text>}
      </div>
      {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
      <form className={s.row} onSubmit={(e) => { e.preventDefault(); save(); }}>
        <Field className={s.grow} label="Guardarlo como"><Input value={name} maxLength={60} onChange={(_, x) => setName(x.value)} /></Field>
        <Button type="submit" appearance="primary" disabled={busy || !name.trim() || !fields.length}>{busy ? 'Guardando…' : 'Guardar en Datos'}</Button>
      </form>
    </div>
  );
}

/** Everything the apps that are on say they have, to look through and search. */
export default function DataCatalog({ api, apps, sources, onSaved }) {
  const s = useStyles();
  const on = apps.filter((a) => a.on);
  const keys = on.map((a) => a.key).join(',');
  const [catalogs, setCatalogs] = useState({}); // app key → { datasets, error }
  const [only, setOnly] = useState('all');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(null);

  useEffect(() => {
    let stale = false;
    setCatalogs({});
    keys.split(',').filter(Boolean).forEach((key) => {
      api(`apps/${key}/catalog`).catch((e) => ({ datasets: [], error: e.message })).then((r) => { if (!stale) setCatalogs((c) => ({ ...c, [key]: r })); });
    });
    return () => { stale = true; };
  }, [api, keys]);

  if (!on.length) return null;
  const words = fold(query).split(/\s+/).filter(Boolean);
  const matches = (a, d) => {
    const text = fold([a.name, d.name, d.group, d.description, ...d.fields.flatMap((f) => [f.label, f.description])].join(' '));
    return words.every((w) => text.includes(w));
  };
  const chosen = on.some((a) => a.key === only) ? only : 'all';
  const sections = on.filter((a) => chosen === 'all' || a.key === chosen).map((a) => ({ a, got: catalogs[a.key], found: (catalogs[a.key]?.datasets || []).filter((d) => matches(a, d)) }));
  const nothing = words.length > 0 && sections.every((x) => x.got && !x.got.error && !x.found.length);

  return (
    <Section icon={<Library24Regular />} title="Catálogo de datos" description="Lo que cada app dice que puede darte. Abre uno para ver tus datos y elegir qué campos quieres.">
      <div className={s.bar}>
        {on.length > 1 ? (
          <TabList className={s.tabs} size="small" selectedValue={chosen} onTabSelect={(_, d) => setOnly(d.value)} aria-label="Apps del catálogo">
            <Tab value="all">Todas</Tab>{on.map((a) => <Tab key={a.key} value={a.key}>{a.name}</Tab>)}
          </TabList>
        ) : <span />}
        <Input className={s.search} type="search" contentBefore={<Search20Regular />} placeholder="Buscar: saldo, sprint, racha…" aria-label="Buscar en el catálogo" value={query} onChange={(_, d) => setQuery(d.value)} />
      </div>
      {nothing && <Text className={s.muted}>Nada coincide con «{query}».</Text>}
      {sections.map(({ a, got, found }) => (!got ? <Spinner key={a.key} size="tiny" label={`Leyendo ${a.name}…`} />
        : got.error ? <MessageBar key={a.key} intent="warning"><MessageBarBody>{got.error}.</MessageBarBody></MessageBar>
          : found.length > 0 && (
            <div key={a.key}>
              {[...new Set(found.map((d) => d.group))].map((group) => (
                <div key={group}>
                  <Text as="h3" size={200} weight="semibold" block className={s.group}>{a.name}{group && ` · ${group}`}</Text>
                  {found.filter((d) => d.group === group).map((d) => {
                    const id = `${a.key}/${d.id}`;
                    const kept = sources.some((x) => x.connectionId === a.connectionId && x.dataset === d.id);
                    return (
                      <div key={id} className={s.item} data-dataset={id}>
                        <button type="button" className={s.head} aria-expanded={open === id} onClick={() => setOpen(open === id ? null : id)}>
                          {open === id ? <ChevronDown20Regular /> : <ChevronRight20Regular />}
                          <span className={s.main}><Text weight="semibold">{d.name}</Text><Text size={200} className={s.muted}>{d.description}</Text></span>
                          {kept && <Badge className={s.tag} appearance="tint" color="success">Guardado</Badge>}
                        </button>
                        {open === id && <Dataset api={api} app={a} d={d} onSaved={onSaved} />}
                      </div>
                    );
                  })}
                </div>
              ))}
            </div>
          )))}
    </Section>
  );
}
