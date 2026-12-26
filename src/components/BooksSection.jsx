import { useCallback, useEffect, useState } from 'react';
import { Button, MessageBar, MessageBarActions, MessageBarBody, Spinner, Text, makeStyles, tokens } from '@fluentui/react-components';
import { DataBarVertical24Regular } from '@fluentui/react-icons';
import Library from './Library.jsx';
import Section from './Section.jsx';
import { day, time } from '../lib/format.js';

const useStyles = makeStyles({
  stats: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: '12px' },
  stat: { display: 'flex', flexDirection: 'column', gap: '2px' },
  muted: { color: tokens.colorNeutralForeground3 },
  chart: { display: 'flex', alignItems: 'flex-end', gap: '3px', height: '96px', borderBottom: `1px solid ${tokens.colorNeutralStroke1}` },
  bar: { flex: 1, minHeight: '2px', backgroundColor: tokens.colorNeutralStroke1, borderRadius: '2px 2px 0 0' },
  axis: { display: 'flex', justifyContent: 'space-between' },
});

const localDay = (iso) => new Date(`${iso}T12:00:00`);

/** What has been read on the readers in the last 30 days, and the library. */
export default function BooksSection({ api, ask }) {
  const s = useStyles();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => api('reading/books').then((d) => { setData(d); setError(null); }, (e) => setError(e.message)), [api]);
  useEffect(() => { load(); }, [load]);

  if (error) return <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody><MessageBarActions><Button size="small" onClick={load}>Reintentar</Button></MessageBarActions></MessageBar>;
  if (!data) return <Spinner size="tiny" label="Cargando tu lectura…" />;
  const top = Math.max(data.goal, ...data.days.map((d) => d.minutes));
  const total = data.days.reduce((n, d) => n + d.minutes, 0);
  const stats = [['Hoy', `${time(data.today.minutes)}`], ['Racha', data.today.streak === 1 ? '1 día' : `${data.today.streak} días`], ['Últimos 30 días', time(total)], ['Días con lectura', `${data.days.filter((d) => d.minutes).length} de 30`]];

  return (
    <>
      <Section icon={<DataBarVertical24Regular />} title="Tu lectura" description={`Tiempo activo en el lector. Tu meta es de ${data.goal} min al día.`}>
        <div className={s.stats}>
          {stats.map(([k, v]) => <div key={k} className={s.stat}><Text size={200} className={s.muted}>{k}</Text><Text size={500} weight="semibold">{v}</Text></div>)}
        </div>
        <div>
          <div className={s.chart} role="img" aria-label={`Minutos leídos por día en los últimos 30 días: ${time(total)} en total`}>
            {data.days.map((d) => <div key={d.date} title={`${day(localDay(d.date))}: ${d.minutes} min`} className={s.bar} style={{ height: `${(100 * d.minutes) / top}%`, ...(d.minutes >= data.goal ? { backgroundColor: tokens.colorBrandBackground } : {}) }} />)}
          </div>
          <div className={s.axis}><Text size={200} className={s.muted}>{day(localDay(data.days[0].date))}</Text><Text size={200} className={s.muted}>En azul, los días que cumpliste la meta</Text><Text size={200} className={s.muted}>hoy</Text></div>
        </div>
      </Section>
      <Library api={api} ask={ask} reading={data.books} />
    </>
  );
}
