import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, MessageBar, MessageBarActions, MessageBarBody, ProgressBar, Spinner, Text, makeStyles, tokens } from '@fluentui/react-components';
import { BookOpen24Regular, DataBarVertical24Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';

const useStyles = makeStyles({
  stats: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: '12px' },
  stat: { display: 'flex', flexDirection: 'column', gap: '2px' },
  muted: { color: tokens.colorNeutralForeground3 },
  chart: { display: 'flex', alignItems: 'flex-end', gap: '3px', height: '96px', borderBottom: `1px solid ${tokens.colorNeutralStroke1}` },
  bar: { flex: 1, minHeight: '2px', backgroundColor: tokens.colorNeutralStroke1, borderRadius: '2px 2px 0 0' },
  axis: { display: 'flex', justifyContent: 'space-between' },
  list: { display: 'flex', flexDirection: 'column' },
  book: { display: 'flex', flexDirection: 'column', gap: '8px', padding: '16px 0', borderTop: `1px solid ${tokens.colorNeutralStroke2}`, ':first-child': { borderTop: 'none', paddingTop: 0 } },
  head: { display: 'flex', gap: '8px 12px', alignItems: 'baseline', flexWrap: 'wrap' },
  grow: { flex: 1, minWidth: '180px' },
  facts: { display: 'flex', columnGap: '16px', rowGap: '2px', flexWrap: 'wrap', color: tokens.colorNeutralForeground3 },
});

const time = (min) => (min < 60 ? `${min} min` : `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} min` : ''}`);
const day = (d) => new Date(d).toLocaleDateString('es', { day: 'numeric', month: 'short' });
const localDay = (iso) => new Date(`${iso}T12:00:00`);

/** What has been read on the readers: the last 30 days, and each book. */
export default function BooksSection({ api }) {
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
      <Section icon={<BookOpen24Regular />} title="Libros" description="Los que has abierto en el lector, con su avance.">
        {!data.books.length && <Text className={s.muted}>Todavía no hay sesiones de lectura. Aparecen solas cuando lees más de un minuto y el lector sincroniza.</Text>}
        <div className={s.list}>
          {data.books.map((b) => (
            <div key={b.id} className={s.book} data-book={b.id}>
              <div className={s.head}>
                <div className={s.grow}><Text weight="semibold" size={400}>{b.title || 'Sin título'}</Text>{b.author && <Text className={s.muted}> · {b.author}</Text>}</div>
                {b.pct >= 99 ? <Badge appearance="tint" color="success">Terminado</Badge> : <Text weight="semibold">{b.pct} %</Text>}
              </div>
              <ProgressBar value={b.pct / 100} thickness="large" aria-label={`Avance de ${b.title}`} />
              <Text size={200} className={s.facts}>
                <span>{time(b.minutes)}</span>
                <span>{b.pages} páginas</span>
                <span>{b.sessions === 1 ? '1 sesión' : `${b.sessions} sesiones`} en {b.days === 1 ? '1 día' : `${b.days} días`}</span>
                {b.pagesPerHour > 0 && <span>{b.pagesPerHour} páginas por hora</span>}
                {b.leftMinutes > 0 && <span>faltan unas {time(b.leftMinutes)}</span>}
                <span>última vez: {day(b.last * 1000)}</span>
              </Text>
            </div>
          ))}
        </div>
      </Section>
    </>
  );
}
