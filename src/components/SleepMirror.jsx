import { useEffect, useState } from 'react';
import { Button, Dialog, DialogSurface, DialogTitle, Spinner, Text, makeStyles, tokens } from '@fluentui/react-components';
import { DesignIdeas20Regular, Library20Regular } from '@fluentui/react-icons';
import { useApi } from '../auth.jsx';
import { panelSize } from '../lib/orientation.js';

const useStyles = makeStyles({
  box: { display: 'flex', gap: '20px', flexWrap: 'wrap', alignItems: 'flex-start' },
  frame: { padding: '10px 10px 22px', backgroundColor: '#4a4a4a', borderRadius: '12px', lineHeight: 0, border: 'none', cursor: 'zoom-in', boxSizing: 'border-box', maxWidth: '100%' },
  img: { display: 'block', width: '100%', height: 'auto', mixBlendMode: 'multiply' },
  // The panel's paper colour, under the black pixels.
  paper: { display: 'block', backgroundColor: '#e9e7e1' },
  info: { display: 'flex', flexDirection: 'column', gap: '6px', flex: '1 1 220px', maxWidth: '420px' },
  off: { display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' },
  muted: { color: tokens.colorNeutralForeground3 },
  // Exact size, one image pixel per screen pixel of the reader.
  big: { width: 'fit-content', maxWidth: '96vw', padding: '16px', boxSizing: 'border-box' },
  bigImg: { display: 'block', maxWidth: '100%', height: 'auto', mixBlendMode: 'multiply' },
});

const hhmm = (iso) => {
  const d = new Date(iso);
  const time = d.toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', hour12: false });
  return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString('es', { day: 'numeric', month: 'short' })} ${time}`;
};

/** What the reader's panel shows while it sleeps: the last picture the server gave it. */
export default function SleepMirror({ device, onDesign, onGallery }) {
  const s = useStyles();
  const api = useApi();
  const [shown, setShown] = useState(null);
  const [error, setError] = useState(null);
  const [big, setBig] = useState(false);

  // `device` changes after saving its screens, which may turn the sleep screen on or off.
  useEffect(() => {
    let alive = true;
    const load = async () => {
      if (document.hidden) return;
      try {
        const r = await api(`devices/${device.id}/sleep-shown`);
        if (alive) { setShown(r); setError(null); }
      } catch (e) {
        if (alive) setError(e.message);
      }
    };
    load();
    const t = setInterval(load, 30000);
    document.addEventListener('visibilitychange', load);
    return () => { alive = false; clearInterval(t); document.removeEventListener('visibilitychange', load); };
  }, [api, device]);

  if (!shown) {
    return error ? <Text size={200} className={s.muted}>No se pudo traer la pantalla de reposo: {error}</Text>
      : <Spinner size="tiny" label="Trayendo la pantalla de reposo…" />;
  }
  if (!shown.on) {
    return (
      <div className={s.off}>
        <Text size={200} className={s.muted}>Pantalla de reposo apagada. Diséñala o actívala en «Pantallas».</Text>
        <Button size="small" icon={<DesignIdeas20Regular />} onClick={onDesign}>Diseñar</Button>
        <Button size="small" icon={<Library20Regular />} onClick={onGallery}>Mis diseños</Button>
      </div>
    );
  }

  const via = shown.via === 'bluetooth' ? 'Bluetooth' : 'Wi-Fi';
  return (
    <div className={s.box}>
      <button type="button" className={s.frame} style={{ width: panelSize(shown.rotation).w / 2 + 20 }} onClick={() => setBig(true)} aria-label="Ver la pantalla de reposo a tamaño real">
        <span className={s.paper}><img className={s.img} src={shown.png} alt="Lo que muestra el lector en reposo" /></span>
      </button>
      <div className={s.info}>
        <Text weight="semibold">{shown.live ? 'Lo que muestra en reposo' : 'Así se verá en reposo'}</Text>
        {shown.live ? (
          <>
            <Text size={200}>Imagen enviada a las {hhmm(shown.sentAt)}{shown.confirmed ? ' y confirmada por el lector' : '; el lector la confirma en su próximo despertar'}.</Text>
            <Text size={200}>Último contacto: {hhmm(shown.contactAt)} por {via}.</Text>
            {shown.late
              ? <Text size={200}>Debía despertar a las {hhmm(shown.nextAt)} y no lo ha hecho: sigue con esta imagen, y abajo puede decir «Unsync».</Text>
              : <Text size={200}>Próximo despertar: hacia las {hhmm(shown.nextAt)}.</Text>}
          </>
        ) : <Text size={200}>El lector todavía no ha pedido su imagen desde que existe esta vista. Cuando despierte, aquí saldrá la que tiene puesta.</Text>}
        {error && <Text size={200}>Sin actualizar: {error}</Text>}
        <div className={s.off}>
          <Button size="small" appearance="primary" icon={<DesignIdeas20Regular />} onClick={onDesign}>Diseñar</Button>
          <Button size="small" icon={<Library20Regular />} onClick={onGallery}>Mis diseños</Button>
          <Button size="small" onClick={() => setBig(true)}>Ver a tamaño real</Button>
        </div>
      </div>
      {big && (
        <Dialog open onOpenChange={(_, d) => !d.open && setBig(false)}>
          <DialogSurface className={s.big}>
            <DialogTitle>{device.name} · en reposo</DialogTitle>
            <span className={s.paper} style={{ margin: '12px 0' }}><img className={s.bigImg} src={shown.png} alt="Lo que muestra el lector en reposo, a tamaño real" /></span>
            <Button appearance="primary" onClick={() => setBig(false)}>Cerrar</Button>
          </DialogSurface>
        </Dialog>
      )}
    </div>
  );
}
