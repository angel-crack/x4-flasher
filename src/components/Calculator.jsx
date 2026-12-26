import { useEffect, useState } from 'react';
import {
  Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Field, Input, Menu, MenuItem, MenuList, MenuPopover, MenuTrigger,
  MessageBar, MessageBarBody, Spinner, Text, Tooltip, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import { Add20Regular, ArrowDown20Regular, ArrowUp20Regular, Delete20Regular } from '@fluentui/react-icons';
import { useApi } from '../auth.jsx';
import { AGGS, CALCS, STEPS, clean, isDate, isNumber, needsOther, needsValue, newAgg, newKey, newStep, opsFor, valueType } from '../lib/calc.js';
import Pick from './Pick.jsx';
import SampleTable from './SampleTable.jsx';

const MAX_STEPS = 12;
const useStyles = makeStyles({
  surface: { maxWidth: '860px', width: '96vw' },
  form: { display: 'flex', flexDirection: 'column', gap: '14px' },
  two: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', '@media (max-width: 560px)': { gridTemplateColumns: '1fr' } },
  steps: { display: 'flex', flexDirection: 'column', gap: '8px' },
  step: { border: `1px solid ${tokens.colorNeutralStroke2}`, borderRadius: tokens.borderRadiusMedium, padding: '8px 12px 12px' },
  bad: { border: `1px solid ${tokens.colorPaletteRedBorder2}` },
  head: { display: 'flex', alignItems: 'center', gap: '2px' },
  grow: { flex: 1 },
  row: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' },
  field: { flex: '1 1 150px', minWidth: 0 },
  value: { flex: '0 1 150px', minWidth: 0 },
  aggs: { display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '8px' },
  muted: { color: tokens.colorNeutralForeground3 },
  red: { color: tokens.colorPaletteRedForeground1 },
  result: { display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '6px' },
});

/** Data made from other data: pick one, add steps, and see what comes out at each change. `edit`: an existing one. */
export default function Calculator({ sources, edit, start, onSaved, onClose }) {
  const s = useStyles();
  const api = useApi();
  const usable = sources.filter((x) => x.id !== edit?.id);
  const [name, setName] = useState(edit?.name || '');
  const [source, setSource] = useState(edit?.from || start || usable[0]?.id || '');
  const [steps, setSteps] = useState(() => (edit?.steps || []).map((x) => ({ ...x, id: newKey() })));
  const [out, setOut] = useState(null);
  const [asking, setAsking] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const recipe = JSON.stringify({ source, steps: clean(steps) });

  useEffect(() => {
    if (!source) return undefined;
    let stale = false;
    setAsking(true);
    const t = setTimeout(() => {
      api('sources/compute', { method: 'POST', body: JSON.parse(recipe) })
        .then((r) => { if (!stale) { setOut(r); setError(null); } })
        .catch((e) => { if (!stale) setError(e.message); })
        .finally(() => { if (!stale) setAsking(false); });
    }, 300);
    return () => { stale = true; clearTimeout(t); };
  }, [api, source, recipe]);

  const patch = (id, p) => setSteps((l) => l.map((x) => (x.id === id ? { ...x, ...p } : x)));
  const move = (i, by) => setSteps((l) => { const n = [...l]; [n[i], n[i + by]] = [n[i + by], n[i]]; return n; });
  /** The fields a step can use: what the ones before it leave. */
  const fieldsAt = (i) => (out?.stages.length ? out.stages[Math.min(i, out.stages.length - 1)] : out?.inputs[source]?.fields) || [];
  const last = out?.stages.length ? (out.error ? fieldsAt(steps.length) : out.fields) : fieldsAt(0);
  const input = out?.inputs[source];
  const picked = sources.find((x) => x.id === source);
  const capped = input && Number(new URLSearchParams((picked?.path || '').split('?')[1]).get('limit')) === input.total;

  const save = async () => {
    setSaving(true);
    try {
      const body = { name: name.trim(), ...JSON.parse(recipe) };
      const doc = edit ? await api(`sources/derived/${edit.id}`, { method: 'PUT', body }) : await api('sources/derived', { method: 'POST', body });
      await onSaved(doc);
    } catch (e) { setError(e.message); setSaving(false); }
  };

  const pickField = (x, i, key, filter, props) => {
    const all = fieldsAt(i).filter(filter || (() => true)).map((f) => [f.key, f.label]);
    return <Pick value={x[key]} options={all} placeholder={x[key] ? 'Ya no está' : 'Campo'} onPick={(v) => patch(x.id, { [key]: v })} style={{ width: '100%' }} name="Campo" {...props} />;
  };

  const body = (x, i) => {
    const fields = fieldsAt(i);
    const type = fields.find((f) => f.key === x.field)?.type;
    if (x.do === 'filter') {
      return (
        <div className={s.row}>
          <div className={s.field}>{pickField(x, i, 'field', null, { onPick: (v) => { const t = fields.find((f) => f.key === v)?.type; patch(x.id, { field: v, op: opsFor(t)[0][0], value: isDate(t) ? 7 : '' }); } })}</div>
          <div className={s.field}><Pick name="Condición" style={{ width: '100%' }} value={x.op} options={opsFor(type)} onPick={(op) => patch(x.id, { op, value: valueType(type, op) === valueType(type, x.op) ? x.value : '' })} /></div>
          {needsValue(x.op) && <Input className={s.value} aria-label="Valor" type={valueType(type, x.op)} value={String(x.value ?? '')} placeholder="Valor" onChange={(_, d) => patch(x.id, { value: d.value })} />}
        </div>
      );
    }
    if (x.do === 'calc') {
      const other = x.other || (x.number !== undefined && x.number !== null ? '#' : '');
      return (
        <div className={s.row}>
          <div className={s.field}>{pickField(x, i, 'field', (f) => (x.op === 'days' ? isDate(f.type) : isNumber(f.type)))}</div>
          <div className={s.field}><Pick name="Operación" style={{ width: '100%' }} value={x.op} options={CALCS} onPick={(op) => {
            const ok = fields.filter((f) => (op === 'days' ? isDate(f.type) : isNumber(f.type)));
            patch(x.id, { op, field: ok.some((f) => f.key === x.field) ? x.field : ok[0]?.key || '' });
          }} /></div>
          {needsOther(x.op) && (
            <div className={s.field}><Pick name="Con qué" style={{ width: '100%' }} value={other} placeholder="Campo o número" options={[['#', 'Un número…'], ...fields.filter((f) => isNumber(f.type)).map((f) => [f.key, f.label])]}
              onPick={(v) => patch(x.id, v === '#' ? { other: null, number: '' } : { other: v, number: null })} /></div>
          )}
          {needsOther(x.op) && other === '#' && <Input className={s.value} aria-label="Número" type="number" step="any" value={String(x.number)} placeholder="Número" onChange={(_, d) => patch(x.id, { number: d.value })} />}
          <Input className={s.field} aria-label="Nombre del campo nuevo" maxLength={60} value={x.label || ''} placeholder="Cómo se llama (opcional)" onChange={(_, d) => patch(x.id, { label: d.value })} />
        </div>
      );
    }
    if (x.do === 'group') {
      const by = fields.find((f) => f.key === x.by);
      const setAgg = (k, p) => patch(x.id, { aggs: x.aggs.map((a, n) => (n === k ? { ...a, ...p } : a)) });
      const numeric = fields.filter((f) => isNumber(f.type));
      return (
        <>
          <div className={s.row}>
            <div className={s.field}><Pick label="Por" value={x.by || ''} placeholder={x.by ? 'Ya no está' : ''} options={[['', 'Todo junto'], ...fields.map((f) => [f.key, f.label])]} onPick={(v) => patch(x.id, { by: v || null })} /></div>
            {isDate(by?.type) && by.type !== 'month' && <div className={s.field}><Pick label="Cada" value={x.unit} options={[['day', 'Día'], ['month', 'Mes']]} onPick={(unit) => patch(x.id, { unit })} /></div>}
          </div>
          <div className={s.aggs}>
            {x.aggs.map((a, k) => (
              <div key={a.key} className={s.row}>
                <div className={s.field}><Pick name="Qué hacer" style={{ width: '100%' }} value={a.op} options={numeric.length ? AGGS : AGGS.filter(([v]) => v === 'count')} onPick={(op) => setAgg(k, { op, field: op === 'count' ? null : a.field || numeric[0]?.key })} /></div>
                {a.op !== 'count' && <div className={s.field}><Pick name="De qué campo" style={{ width: '100%' }} value={a.field} placeholder={a.field ? 'Ya no está' : 'Campo'} options={numeric.map((f) => [f.key, f.label])} onPick={(field) => setAgg(k, { field })} /></div>}
                <Input className={s.field} aria-label="Nombre del resultado" maxLength={60} value={a.label || ''} placeholder="Cómo se llama (opcional)" onChange={(_, d) => setAgg(k, { label: d.value })} />
                {x.aggs.length > 1 && <Button size="small" appearance="subtle" icon={<Delete20Regular />} aria-label="Quitar resultado" onClick={() => patch(x.id, { aggs: x.aggs.filter((_, n) => n !== k) })} />}
              </div>
            ))}
            {x.aggs.length < 6 && <div><Button size="small" appearance="subtle" icon={<Add20Regular />} onClick={() => patch(x.id, { aggs: [...x.aggs, newAgg(x.aggs.some((a) => a.op === 'count') ? numeric[0] : null)] })}>Otro resultado</Button></div>}
          </div>
        </>
      );
    }
    if (x.do === 'sort') {
      return (
        <div className={s.row}>
          <div className={s.field}>{pickField(x, i, 'field')}</div>
          <div className={s.field}><Pick name="Orden" style={{ width: '100%' }} value={x.desc ? 'd' : 'a'} onPick={(v) => patch(x.id, { desc: v === 'd' })}
            options={isNumber(type) ? [['d', 'De mayor a menor'], ['a', 'De menor a mayor']] : isDate(type) ? [['d', 'Lo más reciente primero'], ['a', 'Lo más antiguo primero']] : [['a', 'De la A a la Z'], ['d', 'De la Z a la A']]} /></div>
        </div>
      );
    }
    if (x.do === 'limit') return <div className={s.row}><Input type="number" min={1} max={500} aria-label="Cuántos" value={String(x.n)} style={{ width: 100 }} onChange={(_, d) => patch(x.id, { n: d.value })} /><Text>registros</Text></div>;
    const other = out?.inputs[x.sourceId]?.fields || [];
    return (
      <div className={s.row}>
        <div className={s.field}><Pick label="Con" value={x.sourceId} options={usable.map((o) => [o.id, o.name])} placeholder="Elige un dato" onPick={(v) => patch(x.id, { sourceId: v, left: null, right: null })} /></div>
        <div className={s.field}><Pick label="Donde" value={x.left || ''} options={[['', 'Siempre (su primer registro)'], ...fields.map((f) => [f.key, f.label])]}
          onPick={(v) => patch(x.id, { left: v || null, right: v ? x.right || other[0]?.key || null : null })} /></div>
        {x.left && <div className={s.field}><Pick label="Es igual a" value={x.right || ''} options={other.map((f) => [f.key, f.label])} placeholder="Campo" onPick={(right) => patch(x.id, { right })} /></div>}
      </div>
    );
  };

  return (
    <Dialog open modalType="alert" onOpenChange={(_, d) => !d.open && onClose()}>
      <DialogSurface className={s.surface}>
        <DialogBody>
          <DialogTitle>{edit ? 'Editar cálculo' : 'Nuevo cálculo'}</DialogTitle>
          <DialogContent className={s.form}>
            <div className={s.two}>
              <Field label="Nombre" required><Input maxLength={60} value={name} placeholder="Gasto por categoría" onChange={(_, d) => setName(d.value)} /></Field>
              <Field label="Partir de" hint={input && (capped ? `Trae ${input.total}, su máximo ahora: edita ese dato si quieres más.` : `Trae ${input.total} registro${input.total === 1 ? '' : 's'}.`)}>
                <Pick name="Partir de" value={source} options={usable.map((x) => [x.id, x.name])} onPick={(v) => { setOut(null); setSource(v); }} />
              </Field>
            </div>
            <div className={s.steps}>
              {steps.map((x, i) => {
                const wrong = out?.error && out.step === i;
                return (
                  <div key={x.id} className={mergeClasses(s.step, wrong && s.bad)} data-step={x.do}>
                    <div className={s.head}>
                      <Text weight="semibold" className={s.grow}>{i + 1}. {STEPS[x.do].label}</Text>
                      <Tooltip content="Subir" relationship="label"><Button size="small" appearance="subtle" icon={<ArrowUp20Regular />} disabled={!i} onClick={() => move(i, -1)} /></Tooltip>
                      <Tooltip content="Bajar" relationship="label"><Button size="small" appearance="subtle" icon={<ArrowDown20Regular />} disabled={i === steps.length - 1} onClick={() => move(i, 1)} /></Tooltip>
                      <Tooltip content="Quitar paso" relationship="label"><Button size="small" appearance="subtle" icon={<Delete20Regular />} onClick={() => setSteps(steps.filter((o) => o.id !== x.id))} /></Tooltip>
                    </div>
                    {body(x, i)}
                    {wrong && <Text size={200} className={s.red}>No se puede: {out.error}.</Text>}
                  </div>
                );
              })}
              <div>
                <Menu>
                  <MenuTrigger disableButtonEnhancement><Button icon={<Add20Regular />} disabled={!out || steps.length >= MAX_STEPS}>Añadir paso</Button></MenuTrigger>
                  <MenuPopover><MenuList>
                    {Object.entries(STEPS).map(([k, v]) => <MenuItem key={k} disabled={k === 'join' && usable.length < 2} subText={v.hint} onClick={() => setSteps([...steps, newStep(k, last, usable.filter((o) => o.id !== source))])}>{v.label}</MenuItem>)}
                  </MenuList></MenuPopover>
                </Menu>
              </div>
            </div>
            <div>
              <div className={s.result}><Text weight="semibold">Resultado</Text>{asking && <Spinner size="extra-tiny" aria-label="Calculando" />}</div>
              {out && (out.error && out.step === null ? <MessageBar intent="error"><MessageBarBody>{out.error}</MessageBarBody></MessageBar>
                : out.error ? <Text className={s.muted}>Corrige el paso {out.step + 1} para ver el resultado.</Text>
                  : <SampleTable label="Resultado del cálculo" fields={out.fields} rows={out.rows} total={out.total} max={8} />)}
            </div>
            {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
          </DialogContent>
          <DialogActions>
            <Button onClick={onClose}>Cancelar</Button>
            <Button appearance="primary" disabled={saving || asking || !name.trim() || !out || !!out.error} onClick={save}>{saving ? 'Guardando…' : 'Guardar'}</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
