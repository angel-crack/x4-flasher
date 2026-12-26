import { useEffect, useState } from 'react';
import {
  Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Menu, MenuItem, MenuList, MenuPopover, MenuTrigger,
  MessageBar, MessageBarBody, Spinner, Text, ToggleButton, makeStyles, tokens,
} from '@fluentui/react-components';
import { useApi } from '../auth.jsx';
import DataFields from './DataFields.jsx';

// The same as charts.py: its name and the cells it takes (20 px each).
const VISUALS = [
  ['number', 'Número', 8, 6], ['ring', 'Anillo', 7, 7], ['progress', 'Progreso', 12, 8], ['bars', 'Barras', 24, 9], ['columns', 'Columnas', 24, 11],
  ['line', 'Línea', 24, 10], ['donut', 'Dona', 24, 9], ['table', 'Tabla', 24, 10], ['list', 'Lista', 12, 7],
];
const useStyles = makeStyles({
  surface: { maxWidth: '820px', width: '96vw' },
  kinds: { display: 'flex', gap: '6px', flexWrap: 'wrap', marginBottom: '16px' },
  body: { display: 'flex', gap: '20px', alignItems: 'flex-start', '@media (max-width: 700px)': { flexDirection: 'column', alignItems: 'stretch' } },
  stage: { flex: 1, minWidth: 0, minHeight: '240px', display: 'grid', placeItems: 'center', backgroundColor: '#e9e7e1', borderRadius: tokens.borderRadiusMedium, padding: '16px', boxSizing: 'border-box' },
  pic: { maxWidth: '100%', height: 'auto', mixBlendMode: 'multiply' },
  nowrap: { whiteSpace: 'nowrap' },
  side: { flex: '0 0 240px', display: 'flex', flexDirection: 'column', gap: '10px' },
});

/** One of the person's data drawn in every way the reader can, to choose one and put it on a sleep screen. */
export default function VisualDialog({ source, devices, onPlace, onClose }) {
  const s = useStyles();
  const api = useApi();
  const [info, setInfo] = useState(null);
  const [w, setW] = useState(null);
  const [png, setPng] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api(`sources/${source.id}/fields`).then((r) => {
      setInfo(r);
      const has = (types) => r.fields.some((f) => types.includes(f.type));
      const style = !has(['number', 'money', 'percent', 'minutes']) ? 'table' : r.record || r.total === 1 ? 'number' : has(['date', 'month']) ? 'columns' : 'bars';
      setW({ style });
    }).catch((e) => setError(e.message));
  }, [api, source.id]);

  const widget = w && { id: 'nuevo', type: 'data', sourceId: source.id, x: 0, y: 0, w: VISUALS.find((v) => v[0] === w.style)[2], h: VISUALS.find((v) => v[0] === w.style)[3], ...w };
  const asked = widget && JSON.stringify(widget);
  useEffect(() => {
    if (!asked) return undefined;
    let stale = false;
    const t = setTimeout(() => {
      api(`sources/${source.id}/picture`, { method: 'POST', body: JSON.parse(asked) })
        .then((r) => { if (!stale) { setPng(r.png); setError(null); } }).catch((e) => { if (!stale) setError(e.message); });
    }, 200);
    return () => { stale = true; clearTimeout(t); };
  }, [api, source.id, asked]);

  const place = (fresh) => (devices.length === 1
    ? <Button className={s.nowrap} appearance={fresh ? 'secondary' : 'primary'} disabled={!png} onClick={() => onPlace(devices[0], widget, fresh)}>{fresh ? 'En un diseño nuevo' : 'Poner en el reposo'}</Button>
    : (
      <Menu>
        <MenuTrigger disableButtonEnhancement><Button className={s.nowrap} appearance={fresh ? 'secondary' : 'primary'} disabled={!png}>{fresh ? 'En un diseño nuevo' : 'Poner en el reposo'}</Button></MenuTrigger>
        <MenuPopover><MenuList>{devices.map((d) => <MenuItem key={d.id} onClick={() => onPlace(d, widget, fresh)}>{d.name}</MenuItem>)}</MenuList></MenuPopover>
      </Menu>
    ));

  return (
    <Dialog open onOpenChange={(_, d) => !d.open && onClose()}>
      <DialogSurface className={s.surface}>
        <DialogBody>
          <DialogTitle>{source.name}</DialogTitle>
          <DialogContent>
            {!w ? !error && <Spinner label="Leyendo…" /> : (
              <>
                <div className={s.kinds} role="group" aria-label="Cómo se muestra">
                  {VISUALS.map(([k, label]) => <ToggleButton key={k} size="small" checked={w.style === k} onClick={() => setW({ ...w, style: k })}>{label}</ToggleButton>)}
                </div>
                <div className={s.body}>
                  <div className={s.stage}>{png ? <img className={s.pic} src={png} alt={`${source.name}, como lo dibuja el lector`} /> : <Spinner size="tiny" />}</div>
                  <div className={s.side}><DataFields w={w} info={info} onPatch={(p) => setW({ ...w, ...p })} /></div>
                </div>
              </>
            )}
            {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
            {!devices.length && <Text size={200}>Empareja un lector, o crea uno de prueba en Ver, para ponerlo en su pantalla.</Text>}
          </DialogContent>
          <DialogActions>
            <Button onClick={onClose}>Cerrar</Button>
            {devices.length > 0 && <>{place(true)}{place(false)}</>}
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
