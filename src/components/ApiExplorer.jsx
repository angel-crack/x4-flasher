import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, Field, Input, MessageBar, MessageBarBody, Spinner, Tab, TabList, Text, makeStyles, tokens } from '@fluentui/react-components';
import { ChevronDown16Regular, ChevronRight16Regular, Save16Regular, Search24Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';
import FormDialog from './FormDialog.jsx';

const useStyles = makeStyles({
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

/** Any call of a third-party API, to pick a piece from. The own apps have their catalog (DataCatalog.jsx). */
export default function ApiExplorer({ api, connections, start, onSaved }) {
  const s = useStyles();
  const usable = connections;
  const [chosen, setChosen] = useState(start?.id);
  const conn = usable.find((c) => c.id === chosen) || usable[0];
  const [path, setPath] = useState('/');
  const [res, setRes] = useState(null); // { loading } | { error } | { data, path, conn }
  const [save, setSave] = useState(null);
  useEffect(() => { if (start) setChosen(start.id); }, [start]);

  const pick = (id) => { setChosen(id); setRes(null); setPath('/'); };

  const call = useCallback(async () => {
    setRes({ loading: true });
    const p = path.startsWith('/') ? path : `/${path}`;
    try {
      const r = await api(`connections/${conn.id}/test`, { method: 'POST', body: { path: p } });
      setRes(r.ok ? { data: r.data, path: p, conn } : { error: r.error || `La API respondió HTTP ${r.status}` });
    } catch (e) { setRes({ error: e.message }); }
  }, [api, conn, path]);

  if (!conn) return null;
  return (
    <Section icon={<Search24Regular />} title="Explorar una API" description="Pide una ruta y guarda la parte de la respuesta que te interese.">
      {usable.length > 1 && (
        <TabList selectedValue={conn.id} onTabSelect={(_, d) => pick(d.value)}>
          {usable.map((c) => <Tab key={c.id} value={c.id}>{c.name}</Tab>)}
        </TabList>
      )}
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
