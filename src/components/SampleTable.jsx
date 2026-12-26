import { Text, makeStyles, mergeClasses, tokens } from '@fluentui/react-components';
import { isNumber } from '../lib/calc.js';
import { sayValue } from '../lib/format.js';

const useStyles = makeStyles({
  scroll: { overflowX: 'auto', borderRadius: tokens.borderRadiusMedium, border: `1px solid ${tokens.colorNeutralStroke2}` },
  table: { borderCollapse: 'collapse', width: '100%', fontSize: tokens.fontSizeBase200 },
  cell: { padding: '6px 12px', textAlign: 'left', whiteSpace: 'nowrap', maxWidth: '320px', overflow: 'hidden', textOverflow: 'ellipsis', borderBottom: `1px solid ${tokens.colorNeutralStroke3}` },
  num: { textAlign: 'right', fontVariantNumeric: 'tabular-nums' },
  th: { color: tokens.colorNeutralForeground3, fontWeight: tokens.fontWeightRegular },
  muted: { color: tokens.colorNeutralForeground3 },
});

/** The first records of some data, as a person reads them. */
export default function SampleTable({ label, fields, rows, total, max = 5 }) {
  const s = useStyles();
  if (!rows.length) return <div><Text className={s.muted}>Nada por ahora.</Text></div>;
  return (
    <div>
      <div className={s.scroll} tabIndex={0} role="region" aria-label={label}>
        <table className={s.table}>
          <thead><tr>{fields.map((f) => <th key={f.key} className={mergeClasses(s.cell, s.th, isNumber(f.type) && s.num)}>{f.label}</th>)}</tr></thead>
          <tbody>{rows.slice(0, max).map((x, i) => (
            <tr key={i}>{fields.map((f) => <td key={f.key} className={mergeClasses(s.cell, isNumber(f.type) && s.num)}>{sayValue(x[f.key], f.type)}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
      {total > max && <Text size={200} className={s.muted}>{max} de {total}</Text>}
    </div>
  );
}
