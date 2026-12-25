import { useCallback, useEffect, useState } from 'react';
import {
  Badge, Button, Dialog, DialogSurface, DialogTitle, Dropdown, Menu, MenuItem, MenuList, MenuPopover, MenuTrigger, Option, Spinner,
  Switch, Text, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import {
  Battery820Regular, Delete20Regular, DesignIdeas20Regular, Edit20Regular, Library20Regular, MoreHorizontal20Regular, Rename20Regular,
} from '@fluentui/react-icons';
import { useApi } from '../auth.jsx';
import { panelSize } from '../lib/orientation.js';
import { screenLabel } from './ScreensEditor.jsx';

const useStyles = makeStyles({
  card: { display: 'flex', flexDirection: 'column', gap: '16px', padding: '16px', borderRadius: tokens.borderRadiusLarge, border: `1px solid ${tokens.colorNeutralStroke2}` },
  head: { display: 'flex', gap: '10px', alignItems: 'flex-start' },
  who: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '2px' },
  title: { display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' },
  meta: { display: 'flex', columnGap: '14px', rowGap: '2px', flexWrap: 'wrap', color: tokens.colorNeutralForeground3, fontSize: tokens.fontSizeBase200, lineHeight: tokens.lineHeightBase300 },
  battery: { display: 'inline-flex', alignItems: 'center', gap: '4px' },
  tag: { whiteSpace: 'nowrap', flexShrink: 0 },
  body: { display: 'flex', gap: '24px', flexWrap: 'wrap', alignItems: 'flex-start' },
  frame: {
    padding: '10px 10px 22px', backgroundColor: '#4a4a4a', borderRadius: '12px', lineHeight: 0, border: 'none', cursor: 'zoom-in', boxSizing: 'border-box', maxWidth: '100%',
    ':focus-visible': { outline: `2px solid ${tokens.colorStrokeFocus2}`, outlineOffset: '2px' },
  },
  // The panel's paper colour, under the black pixels.
  paper: { display: 'block', backgroundColor: '#e9e7e1' },
  img: { display: 'block', width: '100%', height: 'auto', mixBlendMode: 'multiply' },
  blank: {
    width: '260px', height: '432px', borderRadius: '12px', border: `1px dashed ${tokens.colorNeutralStroke1}`, boxSizing: 'border-box', padding: '24px',
    display: 'grid', placeItems: 'center', textAlign: 'center', color: tokens.colorNeutralForeground3,
  },
  side: { flex: '1 1 280px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: '20px' },
  block: { display: 'flex', flexDirection: 'column', gap: '8px' },
  line: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' },
  grow: { flex: 1 },
  rule: { borderTop: `1px solid ${tokens.colorNeutralStroke2}`, paddingTop: '20px' },
  muted: { color: tokens.colorNeutralForeground3 },
  bad: { color: tokens.colorPaletteRedForeground1 },
  drop: { minWidth: '96px' },
  big: { width: 'fit-content', maxWidth: '96vw', padding: '16px', boxSizing: 'border-box' },
  // Exact size, one image pixel per screen pixel of the reader.
  bigImg: { display: 'block', maxWidth: '100%', height: 'auto', mixBlendMode: 'multiply' },
});

const hhmm = (iso) => {
  const d = new Date(iso);
  const time = d.toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', hour12: false });
  return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString('es', { day: 'numeric', month: 'short' })} ${time}`;
};

const rel = (iso) => {
  if (!iso) return 'aún sin conectarse';
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return 'visto hace un momento';
  if (s < 5400) return `visto hace ${Math.round(s / 60)} min`;
  if (s < 129600) return `visto hace ${Math.round(s / 3600)} h`;
  return `visto el ${new Date(iso).toLocaleDateString('es', { day: 'numeric', month: 'short' })}`;
};

/** One reader: what it shows while it sleeps, and the pages it shows when asked. */
export default function ReaderCard({ device, presets, onDesign, onGallery, onScreens, onRename, onRemove, onSaved }) {
  const s = useStyles();
  const api = useApi();
  const [shown, setShown] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [big, setBig] = useState(false);
  const test = device.model === 'simulado';
  const sleep = { enabled: false, refreshMinutes: 5, ...device.settings.sleep };

  const look = useCallback(async () => {
    try {
      setShown(await api(`devices/${device.id}/sleep-shown`));
      setError(null);
    } catch (e) { setError(e.message); }
  }, [api, device.id]);
  // `settings` changes after saving a design or its options.
  const settings = JSON.stringify(device.settings);
  useEffect(() => {
    const tick = () => { if (!document.hidden) look(); };
    tick();
    const t = setInterval(tick, 30000);
    document.addEventListener('visibilitychange', tick);
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', tick); };
  }, [look, settings]);

  const saveSleep = async (p) => {
    setBusy(true);
    try {
      const d = await api(`devices/${device.id}`, { method: 'PATCH', body: { settings: { sleep: { enabled: sleep.enabled, refreshMinutes: sleep.refreshMinutes, ...p } } } });
      onSaved(d);
      setError(null);
    } catch (e) { setError(e.message); }
    setBusy(false);
  };

  const online = device.lastSeenAt && Date.now() - new Date(device.lastSeenAt) < 3600e3;
  const pages = device.settings.screens?.length ? device.settings.screens : [{ type: 'status' }];
  const status = () => {
    if (!shown?.on) return null;
    if (test) return 'Así se vería. Este lector es solo para probar: no hay aparato que la reciba.';
    if (!shown.live) return 'Así se verá. El lector aún no ha pedido la imagen.';
    if (shown.late) return `Enviada a las ${hhmm(shown.sentAt)}. Debía despertar a las ${hhmm(shown.nextAt)} y no lo ha hecho.`;
    return `${shown.confirmed ? 'En el lector desde las' : 'Enviada al lector a las'} ${hhmm(shown.sentAt)}, por ${shown.via === 'bluetooth' ? 'Bluetooth' : 'Wi-Fi'}. Próximo despertar: ${hhmm(shown.nextAt)}.`;
  };

  return (
    <article className={s.card} data-reader={device.name}>
      <div className={s.head}>
        <div className={s.who}>
          <div className={s.title}>
            <Text weight="semibold" size={500}>{device.name}</Text>
            {test ? <Badge className={s.tag} appearance="tint" color="informative">De prueba</Badge>
              : <Badge className={s.tag} appearance="tint" color={online ? 'success' : 'subtle'}>{online ? 'En línea' : 'Sin conexión'}</Badge>}
          </div>
          {!test && (
            <div className={s.meta}>
              <span>{rel(device.lastSeenAt)}</span>
              {device.battery != null && <span className={s.battery}><Battery820Regular />{device.battery} %</span>}
              {device.firmware && <span>firmware {device.firmware}</span>}
            </div>
          )}
        </div>
        <Menu>
          <MenuTrigger disableButtonEnhancement><Button appearance="subtle" icon={<MoreHorizontal20Regular />} aria-label={`Más opciones de ${device.name}`} /></MenuTrigger>
          <MenuPopover><MenuList>
            <MenuItem icon={<Rename20Regular />} onClick={onRename}>Cambiar nombre</MenuItem>
            <MenuItem icon={<Delete20Regular />} onClick={onRemove}>Olvidar lector</MenuItem>
          </MenuList></MenuPopover>
        </Menu>
      </div>

      <div className={s.body}>
        {shown?.on ? (
          <button type="button" className={s.frame} style={{ width: panelSize(shown.rotation).w / 2 + 20 }} onClick={() => setBig(true)} aria-label="Ver la pantalla de reposo a tamaño real">
            <span className={s.paper}><img className={s.img} src={shown.png} alt="Lo que muestra el lector en reposo" /></span>
          </button>
        ) : (
          <div className={s.blank}>
            {!shown && !error ? <Spinner size="tiny" /> : <Text size={200}>{sleep.enabled ? 'Elige un diseño para la pantalla de reposo.' : 'Pantalla de reposo apagada.'}</Text>}
          </div>
        )}

        <div className={s.side}>
          <section className={s.block}>
            <div className={s.line}>
              <Text weight="semibold" size={400} className={s.grow}>Pantalla de reposo</Text>
              <Switch aria-label="Pantalla de reposo" checked={sleep.enabled} disabled={busy} onChange={(_, d) => saveSleep({ enabled: d.checked })} />
            </div>
            <Text size={200} className={s.muted}>Lo que queda en el panel mientras el lector duerme.</Text>
            {sleep.enabled && shown && <Text>{shown.custom ? <>Diseño: <strong>{shown.design || 'sin nombre'}</strong></> : 'Automática: junta las páginas que marques abajo.'}</Text>}
            {status() && <Text size={200} className={shown.late && !test ? s.bad : s.muted}>{status()}</Text>}
            {error && <Text size={200} className={s.bad}>No se pudo actualizar: {error}</Text>}
            <div className={s.line}>
              <Button appearance="primary" icon={<DesignIdeas20Regular />} onClick={onDesign}>Diseñar</Button>
              <Button icon={<Library20Regular />} onClick={onGallery}>Mis diseños</Button>
            </div>
            {sleep.enabled && !test && (
              <div className={s.line}>
                <Text size={200}>Despertar cada</Text>
                <Dropdown size="small" className={s.drop} aria-label="Despertar cada" disabled={busy} value={`${sleep.refreshMinutes} min`} selectedOptions={[String(sleep.refreshMinutes)]}
                  onOptionSelect={(_, d) => saveSleep({ refreshMinutes: Number(d.optionValue) })}>
                  {[5, 15, 30, 60].map((m) => <Option key={m} value={String(m)}>{`${m} min`}</Option>)}
                </Dropdown>
                <Text size={200} className={s.muted}>Más tiempo, más batería.</Text>
              </div>
            )}
          </section>

          <section className={mergeClasses(s.block, s.rule)}>
            <Text weight="semibold" size={400}>Pantallas eink</Text>
            <Text size={200} className={s.muted}>Páginas que abres tú en el lector, en Más → Pantallas eink.</Text>
            <Text>{pages.map((p) => screenLabel(p, presets)).join(' · ')}</Text>
            <div className={s.line}><Button icon={<Edit20Regular />} onClick={onScreens}>Ver y editar</Button></div>
          </section>
        </div>
      </div>

      {big && shown?.on && (
        <Dialog open onOpenChange={(_, d) => !d.open && setBig(false)}>
          <DialogSurface className={s.big}>
            <DialogTitle>{device.name} · en reposo</DialogTitle>
            <span className={s.paper} style={{ margin: '12px 0' }}><img className={s.bigImg} src={shown.png} alt="Lo que muestra el lector en reposo, a tamaño real" /></span>
            <Button appearance="primary" onClick={() => setBig(false)}>Cerrar</Button>
          </DialogSurface>
        </Dialog>
      )}
    </article>
  );
}
