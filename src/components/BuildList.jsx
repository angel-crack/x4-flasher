import { useState } from 'react';
import { Badge, Button, Card, Radio, RadioGroup, Text, makeStyles, tokens } from '@fluentui/react-components';
import { ChevronDown20Regular, ChevronLeft20Regular, ChevronRight20Regular, ChevronUp20Regular } from '@fluentui/react-icons';
import { fmtBytes } from '../lib/format.js';

const FEW = 3;
const PAGE = 6;

const useStyles = makeStyles({
  list: { display: 'flex', flexDirection: 'column', gap: '8px' },
  item: { padding: '10px 14px', cursor: 'pointer', width: '100%', boxSizing: 'border-box' },
  row: { display: 'flex', alignItems: 'center', gap: '10px' },
  meta: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' },
  muted: { color: tokens.colorNeutralForeground3 },
  foot: { display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap', marginTop: '8px' },
  grow: { flex: 1 },
});

/** Published builds, newest first: the last three, or all of them six to a page. */
export default function BuildList({ builds, selected, onPick }) {
  const s = useStyles();
  const [all, setAll] = useState(false);
  const [page, setPage] = useState(0);
  const pages = Math.ceil(builds.length / PAGE);
  const from = all ? page * PAGE : 0;
  const shown = builds.slice(from, from + (all ? PAGE : FEW));
  const hidden = selected && !shown.some((b) => b.file === selected) ? builds.find((b) => b.file === selected) : null;

  return (
    <div>
      <RadioGroup value={selected} onChange={(_, d) => onPick(d.value)} className={s.list} aria-label="Builds publicados">
        {shown.map((b, i) => (
          <Card key={b.file} data-build={b.file} className={s.item} appearance={selected === b.file ? 'filled-alternative' : 'outline'} onClick={() => onPick(b.file)}>
            <div className={s.row}>
              <Radio value={b.file} aria-label={`${b.name} ${b.version || ''}`} />
              <div className={s.meta}>
                <Text weight="semibold">{b.name} {b.version && <span className={s.muted}>{b.version}</span>}</Text>
                <Text size={200} className={s.muted}>{[b.date, b.size && fmtBytes(b.size), b.notes].filter(Boolean).join(' · ')}</Text>
              </div>
              {from + i === 0 && <Badge appearance="tint" color="brand">Último</Badge>}
            </div>
          </Card>
        ))}
      </RadioGroup>
      {hidden && <Text size={200} className={s.muted}>Elegido: {hidden.name} {hidden.version}</Text>}
      {builds.length > FEW && (
        <div className={s.foot}>
          <Button appearance="subtle" icon={all ? <ChevronUp20Regular /> : <ChevronDown20Regular />} aria-expanded={all} onClick={() => { setAll(!all); setPage(0); }}>
            {all ? `Ver solo los últimos ${FEW}` : `Ver anteriores (${builds.length - FEW})`}
          </Button>
          <span className={s.grow} />
          {all && pages > 1 && (
            <>
              <Button appearance="subtle" icon={<ChevronLeft20Regular />} aria-label="Builds más nuevos" disabled={page === 0} onClick={() => setPage(page - 1)} />
              <Text size={200}>Página {page + 1} de {pages}</Text>
              <Button appearance="subtle" icon={<ChevronRight20Regular />} aria-label="Builds más antiguos" disabled={page === pages - 1} onClick={() => setPage(page + 1)} />
            </>
          )}
        </div>
      )}
    </div>
  );
}
