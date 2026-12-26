import { Checkbox, Field, Input, Text } from '@fluentui/react-components';
import { isNumber } from '../lib/calc.js';
import Pick from './Pick.jsx';

const HOWS = [['', 'Automático'], ['sum', 'La suma'], ['avg', 'El promedio'], ['max', 'El mayor'], ['min', 'El menor'], ['first', 'El primero'], ['last', 'El último'], ['count', 'Cuántos hay']];

/** What a data widget draws: which field names things, which one measures, and against what. `info`: GET sources/{id}/fields. */
export default function DataFields({ w, info, onPatch }) {
  if (!info) return null;
  if (info.error) return <Text size={200}>{info.error}</Text>;
  const { fields, record } = info;
  const auto = ['', 'Automático'];
  const numeric = fields.filter((f) => isNumber(f.type)).map((f) => [f.key, f.label]);
  const names = fields.filter((f) => !isNumber(f.type) && f.type !== 'boolean').map((f) => [f.key, f.label]);
  const pick = (key, label, options) => <Pick size="small" label={label} value={w[key] || ''} options={options} onPick={(v) => onPatch({ [key]: v || undefined })} />;
  const goal = (label) => (
    <Field label={label} size="small">
      <Input type="number" min={0} step="any" value={w.goal ? String(w.goal) : ''} placeholder="Un número" onChange={(_, d) => onPatch({ goal: Number(d.value) > 0 ? Number(d.value) : undefined })} />
    </Field>
  );

  if (w.style === 'list' || w.style === 'table') {
    if (fields.length < 2) return null;
    const on = w.columns || fields.slice(0, 8).map((f) => f.key);
    return (
      <Field label="Qué campos" size="small">
        <div style={{ display: 'flex', flexDirection: 'column' }}>
          {fields.map((f) => (
            <Checkbox key={f.key} label={f.label} checked={on.includes(f.key)} disabled={!on.includes(f.key) && on.length >= 8} onChange={(_, d) => {
              const next = fields.map((x) => x.key).filter((k) => (k === f.key ? d.checked : on.includes(k)));
              if (next.length) onPatch({ columns: next });
            }} />
          ))}
        </div>
      </Field>
    );
  }
  if (!numeric.length && w.style !== 'number') return <Text size={200}>Este dato no trae números. Haz un cálculo que cuente o agrupe, o usa Lista o Tabla.</Text>;
  if (w.style === 'number' || w.style === 'ring') {
    return (
      <>
        {w.how !== 'count' && pick('valueField', 'Número', [auto, ...numeric])}
        {!record && pick('how', 'Si hay varios registros', HOWS)}
        {w.style === 'ring' && w.how !== 'count' && pick('goalField', 'Meta, de un campo', [auto, ...numeric])}
        {goal(w.style === 'ring' ? 'O una meta fija' : 'De cuánto (opcional)')}
      </>
    );
  }
  if (w.style === 'progress') {
    return <>{!record && pick('labelField', 'Nombre', [auto, ...names])}{pick('valueField', 'Avance', [auto, ...numeric])}{pick('goalField', 'Meta, de un campo', [auto, ...numeric])}{goal('O una meta fija para todos')}</>;
  }
  if (record) return <Text size={200}>Dibuja todos sus números del mismo tipo.</Text>;
  return <>{pick('labelField', w.style === 'line' || w.style === 'columns' ? 'Abajo' : 'Nombre', [auto, ...names])}{pick('valueField', 'Número', [auto, ...numeric])}</>;
}
