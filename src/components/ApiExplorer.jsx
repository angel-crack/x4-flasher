import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, Field, Input, MessageBar, MessageBarBody, Spinner, Tab, TabList, Text, makeStyles, tokens } from '@fluentui/react-components';
import { ChevronDown16Regular, ChevronRight16Regular, Save16Regular, Search24Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';
import FormDialog from './FormDialog.jsx';

const useStyles = makeStyles({
  tiles: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: '8px' },
  tile: {
    display: 'flex', flexDirection: 'column', gap: '4px', padding: '12px', textAlign: 'left', font: 'inherit', color: 'inherit', cursor: 'pointer',
    backgroundColor: 'transparent', borderRadius: tokens.borderRadiusMedium, border: `1px solid ${tokens.colorNeutralStroke2}`,
    ':hover': { backgroundColor: tokens.colorNeutralBackground1Hover },
    ':focus-visible': { outline: `2px solid ${tokens.colorStrokeFocus2}` },
  },
  muted: { color: tokens.colorNeutralForeground3 },
  row: { display: 'flex', gap: '8px', alignItems: 'flex-end', flexWrap: 'wrap' },
  grow: { flex: 1, minWidth: '220px' },
  tree: {
    maxHeight: '460px', overflow: 'auto', padding: '10px 12px', borderRadius: tokens.borderRadiusMedium, backgroundColor: tokens.colorNeutralBackground3,
    fontFamily: tokens.fontFamilyMonospace, fontSize: '12px', lineHeight: '24px',
  },
  node: { display: 'flex', alignItems: 'center', gap: '6px', minWidth: 'max-content' },
  fold: { display: 'inline-flex', alignItems: 'center', gap: '4px', padding: 0, border: 'none', background: 'none', font: 'inherit', color: 'inherit', cursor: 'pointer' },
  kids: { paddingLeft: '18px' },
  value: { color: tokens.colorBrandForeground1 },
  lines: { margin: 0, padding: '12px', whiteSpace: 'pre-wrap', borderRadius: tokens.borderRadiusMedium, backgroundColor: tokens.colorNeutralBackground3, fontSize: '13px', maxHeight: '320px', overflow: 'auto' },
});

const MANY = 25; // children shown at once
const kind = (v) => (Array.isArray(v) ? 'list' : v && typeof v === 'object' ? 'object' : 'value');
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
// Room to grow, within what the server takes (65536 bytes; a reader has little memory).
const MAX_BYTES = 65536;
const bytes = (v) => new Blob([JSON.stringify(v) ?? '']).size;
const step = (k) => String(k).replace(/~/g, '~0').replace(/\//g, '~1'); // JSON Pointer escaping

function Node({ name, value, path, depth, onSave }) {
  const s = useStyles();
  const k = kind(value);
  const [open, setOpen] = useState(depth < 1);
  const [max, setMax] = useState(MANY);
  const kids = k === 'value' ? [] : Object.entries(value);
  return (
    <div>
      <div className={s.node}>
        {k === 'value' ? <><span className={s.muted}>{name}:</span><span className={s.value}>{JSON.stringify(value)?.slice(0, 120)}</span></> : (
          <button type="button" className={s.fold} aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? <ChevronDown16Regular /> : <ChevronRight16Regular />}{name}
            <span className={s.muted}>{k === 'list' ? count(kids.length, 'elemento', 'elementos') : count(kids.length, 'campo', 'campos')}</span>
          </button>
        )}
        <Button size="small" appearance="transparent" icon={<Save16Regular />} title="Guardar como dato" aria-label={`Guardar ${name} como dato`} onClick={() => onSave(path, name, value)} />
      </div>
      {open && kids.length > 0 && (
        <div className={s.kids}>
          {kids.slice(0, max).map(([key, v]) => <Node key={key} name={key} value={v} path={`${path}/${step(key)}`} depth={depth + 1} onSave={onSave} />)}
          {kids.length > max && <Button size="small" appearance="transparent" onClick={() => setMax(max + 100)}>Ver más ({kids.length - max})</Button>}
        </div>
      )}
    </div>
  );
}

/** What each connected app can bring: its ready-made contents, and any call of its API to pick a piece from. */
export default function ApiExplorer({ api, connections, presets, start, onSaved }) {
  const s = useStyles();
  const usable = connections.filter((c) => c.kind !== 'auth0' || c.connected);
  const [chosen, setChosen] = useState(start?.id);
  const conn = usable.find((c) => c.id === chosen) || usable[0];
  const [path, setPath] = useState('/');
  const [res, setRes] = useState(null); // { loading } | { error } | { data, path, conn }
  const [look, setLook] = useState(null); // a ready-made content being shown
  const [save, setSave] = useState(null);
  useEffect(() => { if (start) setChosen(start.id); }, [start]);

  // Ready-made contents belong to an app; the connection is recognised by its address.
  const ready = conn ? presets.filter((p) => p.connected && conn.baseUrl.includes(p.app === 'mylife' ? 'life.' : 'negentropix.app') && conn.baseUrl.includes('life.') === (p.app === 'mylife')) : [];
  const pick = (id) => { setChosen(id); setRes(null); setLook(null); setPath('/'); };

  const call = useCallback(async () => {
    setRes({ loading: true });
    const p = path.startsWith('/') ? path : `/${path}`;
    try {
      const r = await api(`connections/${conn.id}/test`, { method: 'POST', body: { path: p } });
      setRes(r.ok ? { data: r.data, path: p, conn } : { error: r.error || `La API respondió HTTP ${r.status}` });
    } catch (e) { setRes({ error: e.message }); }
  }, [api, conn, path]);

  const show = async (p) => {
    setLook({ preset: p });
    let out;
    try { out = await api('presets/preview', { method: 'POST', body: { type: p.type } }); } catch (e) { out = { error: e.message, lines: [] }; }
    setLook((l) => (l?.preset === p ? { preset: p, ...out } : l));
  };

  if (!conn) return null;
  return (
    <Section icon={<Search24Regular />} title="Qué puedes traer" description="Mira lo que ofrece cada conexión y guarda la parte que te interese como dato.">
      {usable.length > 1 && (
        <TabList selectedValue={conn.id} onTabSelect={(_, d) => pick(d.value)}>
          {usable.map((c) => <Tab key={c.id} value={c.id}>{c.name}</Tab>)}
        </TabList>
      )}
      {ready.length > 0 && (
        <>
          <Text weight="semibold">Listo para usar</Text>
          <div className={s.tiles}>
            {ready.map((p) => (
              <button key={p.type} type="button" className={s.tile} data-ready={p.type} aria-pressed={look?.preset === p} onClick={() => show(p)}>
                <Text weight="semibold">{p.label}</Text>
                <Text size={200} className={s.muted}>{p.description}</Text>
              </button>
            ))}
          </div>
          {look && (look.lines ? (
            <>
              <Text weight="semibold">{look.title || look.preset.label}</Text>
              {look.error ? <MessageBar intent="error"><MessageBarBody>{look.error}</MessageBarBody></MessageBar> : <pre className={s.lines}>{look.lines.join('\n') || 'Sin datos ahora mismo.'}</pre>}
            </>
          ) : <Spinner size="tiny" label="Pidiendo tus datos…" />)}
        </>
      )}

      <Text weight="semibold">Explorar la API</Text>
      <form className={s.row} onSubmit={(e) => { e.preventDefault(); call(); }}>
        <Field className={s.grow} label="Ruta" hint={`Solo lee: pide ${conn.baseUrl} + esta ruta.`}>
          <Input value={path} placeholder="/api/…" onChange={(_, d) => setPath(d.value)} />
        </Field>
        <Button type="submit" appearance="primary" style={{ marginBottom: 20 }} disabled={res?.loading}>Pedir</Button>
      </form>
      {res?.loading && <Spinner size="tiny" label="Pidiendo…" />}
      {res?.error && <MessageBar intent="error" layout="multiline"><MessageBarBody>{res.error}</MessageBarBody></MessageBar>}
      {res && 'data' in res && (
        <>
          <Text size={200}><Badge appearance="tint" color="success">Responde</Badge> Pulsa el disquete junto a una lista, un objeto o un campo para guardarlo como dato.</Text>
          <div className={s.tree}><Node key={res.path} name="respuesta" value={res.data} path="" depth={0} onSave={(select, name, value) => setSave({ select, name: select ? name : '', size: bytes(value) })} /></div>
        </>
      )}
      <FormDialog open={!!save} title="Guardar como dato" initial={{ name: save?.name }}
        fields={[{ key: 'name', label: 'Nombre', required: true, placeholder: 'Mis pendientes', hint: `${res?.path || ''}${save?.select ? ` → ${save.select}` : ''}` }]}
        onSubmit={async (v) => {
          if (save.size > MAX_BYTES) throw new Error(`Son ${Math.round(save.size / 1024)} KB y el máximo es ${MAX_BYTES / 1024} KB. Elige una parte más pequeña.`);
          await api('sources', { method: 'POST', body: { name: v.name, connectionId: res.conn.id, path: res.path, select: save.select, refreshSeconds: 300, maxBytes: Math.min(MAX_BYTES, Math.max(8192, save.size * 2)) } });
          await onSaved(v.name);
        }}
        onClose={() => setSave(null)} />
    </Section>
  );
}
