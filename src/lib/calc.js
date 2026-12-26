/** The words and defaults of calculated data (backend/app/compute.py does the work). */

export const isNumber = (t) => ['number', 'money', 'percent', 'minutes'].includes(t);
export const isDate = (t) => ['date', 'datetime', 'month'].includes(t);

export const STEPS = {
  filter: { label: 'Filtrar', hint: 'Quedarte solo con algunos' },
  calc: { label: 'Calcular', hint: 'Un campo nuevo: porcentaje, resta, acumulado…' },
  group: { label: 'Agrupar', hint: 'Sumar, contar o promediar, en total o por algo' },
  sort: { label: 'Ordenar', hint: 'De mayor a menor, por fecha…' },
  limit: { label: 'Primeros', hint: 'Solo los primeros de la lista' },
  join: { label: 'Combinar', hint: 'Traer campos de otro de tus datos' },
};

const EMPTY = [['empty', 'está vacío'], ['notEmpty', 'no está vacío']];
export function opsFor(type) {
  if (type === 'boolean') return [['yes', 'es sí'], ['no', 'es no']];
  if (isDate(type)) return [['today', 'es hoy'], ['past', 'en los últimos (días)'], ['next', 'en los próximos (días)'], ['thisMonth', 'es de este mes'], ['eq', 'es el'], ['lt', 'antes del'], ['gt', 'después del'], ...EMPTY];
  if (isNumber(type)) return [['gt', 'mayor que'], ['gte', 'mayor o igual a'], ['lt', 'menor que'], ['lte', 'menor o igual a'], ['eq', 'igual a'], ['ne', 'distinto de'], ...EMPTY];
  return [['eq', 'es'], ['ne', 'no es'], ['contains', 'contiene'], ...EMPTY];
}
export const needsValue = (op) => !['yes', 'no', 'today', 'thisMonth', 'empty', 'notEmpty'].includes(op);
export const valueType = (type, op) => (['past', 'next'].includes(op) || isNumber(type) ? 'number' : isDate(type) ? 'date' : 'text');

export const CALCS = [
  ['pct', 'qué porcentaje es de'], ['sub', 'menos'], ['add', 'más'], ['mul', 'por'], ['div', 'dividido entre'],
  ['share', 'su parte del total (%)'], ['running', 'acumulado'], ['abs', 'sin el signo menos'], ['days', 'días que faltan'],
];
export const needsOther = (op) => ['add', 'sub', 'mul', 'div', 'pct'].includes(op);
export const AGGS = [['sum', 'Suma'], ['avg', 'Promedio'], ['max', 'Máximo'], ['min', 'Mínimo'], ['count', 'Cuántos hay']];

export const newKey = () => `c${Math.random().toString(36).slice(2, 9)}`;

/** A step that already does something sensible with the fields there are. */
export function newStep(kind, fields, others) {
  const numeric = fields.find((f) => isNumber(f.type));
  const text = fields.find((f) => !isNumber(f.type) && !isDate(f.type) && f.type !== 'boolean');
  const date = fields.find((f) => isDate(f.type));
  const id = newKey();
  switch (kind) {
    case 'filter': { const f = text || fields[0]; return { id, do: kind, field: f?.key || '', op: opsFor(f?.type)[0][0], value: '' }; }
    case 'calc': return { id, do: kind, key: newKey(), field: (numeric || date)?.key || '', op: numeric ? 'share' : 'days', label: '' };
    case 'group': return { id, do: kind, by: (text || date)?.key || null, unit: 'day', aggs: [newAgg(numeric)] };
    case 'sort': return { id, do: kind, field: (numeric || fields[0])?.key || '', desc: !!numeric };
    case 'limit': return { id, do: kind, n: 5 };
    default: return { id, do: 'join', key: newKey(), sourceId: others[0]?.id || '', left: null, right: null };
  }
}
export const newAgg = (numeric) => (numeric ? { key: newKey(), op: 'sum', field: numeric.key, label: '' } : { key: newKey(), op: 'count', field: null, label: '' });

/** As the server wants them: no half-written numbers, no ids of the page. */
export const clean = (steps) => steps.map(({ id, ...s }) => ({
  ...s,
  ...(s.do === 'calc' ? { number: s.other || s.number === '' || s.number === undefined ? null : Number(s.number), other: s.other || null } : {}),
  ...(s.do === 'limit' ? { n: Math.min(Math.max(Number(s.n) || 1, 1), 500) } : {}),
}));

/** One line that says what a calculated item does. */
export function describe(source, nameOf) {
  const words = (source.steps || []).map((s) => (s.do === 'limit' ? `primeros ${s.n}` : s.do === 'join' ? `combinar con «${nameOf(s.sourceId)}»` : STEPS[s.do].label.toLowerCase()));
  return `De «${nameOf(source.from)}»${words.length ? `: ${words.join(', ')}` : ''}`;
}
