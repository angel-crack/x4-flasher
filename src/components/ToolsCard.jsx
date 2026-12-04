import { useRef } from 'react';
import { Button, Card, Field, Input, Text, makeStyles, mergeClasses, tokens } from '@fluentui/react-components';
import {
  ArrowDownload20Regular, ArrowHookUpLeft20Regular, HardDrive20Regular, Warning20Regular,
} from '@fluentui/react-icons';
import Section from './Section.jsx';
import { describeImage, download, fmtBytes, slug, today } from '../lib/format.js';

const useStyles = makeStyles({
  grid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '12px' },
  tool: { padding: '14px', gap: '6px' },
  danger: { outline: `1px solid ${tokens.colorPaletteRedBorder2}` },
  muted: { color: tokens.colorNeutralForeground3, flex: 1 },
  btn: { alignSelf: 'flex-start', marginTop: '6px' },
});

function Tool({ title, text, children, danger }) {
  const s = useStyles();
  return (
    <Card className={mergeClasses(s.tool, danger && s.danger)} appearance="outline">
      <Text weight="semibold">{title}</Text>
      <Text size={200} className={s.muted}>{text}</Text>
      <div className={s.btn}>{children}</div>
    </Card>
  );
}

function ConfirmText({ onChange }) {
  return (
    <Field label="Escribe RESTAURAR para confirmar">
      <Input autoFocus onChange={(_, d) => onChange(d.value)} />
    </Field>
  );
}

export default function ToolsCard({ f, ask }) {
  const s = useStyles();
  const restoreRef = useRef(null);
  const typed = useRef('');
  const off = !f.connected || f.busy;

  const backupActive = async () => {
    const r = await f.backupActive();
    if (r) download(r.data, `x4pro-${slug(describeImage(r.slot, f.catalog || []).name)}-app${r.idx}-${today()}.bin`);
  };

  const backupFull = async () => {
    const go = await ask({
      title: 'Volcado completo',
      body: <p>Se leerán los 16 MB de flash. Tarda unos 25 minutos; deja la pestaña abierta y el cable conectado.</p>,
      actions: [{ label: 'Cancelar', value: false }, { label: 'Empezar', appearance: 'primary' }],
    });
    if (!go) return;
    const mac = f.device.info.mac;
    const data = await f.backupFull();
    if (data) download(data, `x4pro-flash-${slug(mac)}-${today()}.bin`);
  };

  const swap = async () => {
    const d = f.device;
    const other = describeImage(d.slots[d.ota.inactiveApp], f.catalog || []);
    const go = await ask({
      title: '¿Volver al otro firmware?',
      body: <p>El lector arrancará <strong>app{d.ota.inactiveApp}</strong> ({other.name}) en lugar de app{d.ota.activeApp}.</p>,
      actions: [{ label: 'Cancelar', value: false }, { label: 'Cambiar', appearance: 'primary' }],
    });
    if (!go) return;
    const r = await f.swap();
    if (r) ask({ title: 'Slot cambiado', body: <p>Ahora arranca app{r.slot}. Desconecta y vuelve a conectar el cable, y mantén pulsado el botón de encendido.</p> });
  };

  const restore = async (file) => {
    if (!file) return;
    const data = new Uint8Array(await file.arrayBuffer());
    typed.current = '';
    const go = await ask({
      title: 'Restaurar volcado completo',
      body: () => (
        <>
          <p>Vas a sobrescribir <strong>toda</strong> la flash con <code>{file.name}</code> ({fmtBytes(data.length)}). Esto reemplaza bootloader, particiones, ajustes y firmware.</p>
          <ConfirmText onChange={(v) => { typed.current = v; }} />
        </>
      ),
      actions: [{ label: 'Cancelar', value: false }, { label: 'Restaurar', appearance: 'primary', validate: () => typed.current.trim() === 'RESTAURAR' }],
    });
    if (!go) return;
    if (await f.restoreFull(data)) {
      ask({ title: 'Volcado restaurado', body: <p>Desconecta y vuelve a conectar el cable, y mantén pulsado el botón de encendido.</p> });
    }
  };

  return (
    <Section num={4} title="Respaldo y recuperación" description="Haz un respaldo antes de probar tus builds.">
      <div className={s.grid}>
        <Tool title="Respaldar firmware activo" text="Descarga el firmware que está corriendo como .bin instalable. Tarda unos minutos.">
          <Button icon={<ArrowDownload20Regular />} disabled={off} onClick={backupActive}>Descargar .bin</Button>
        </Tool>
        <Tool title="Volver al firmware anterior" text="Cambia el arranque al otro slot sin escribir firmware. Ideal si tu build falla.">
          <Button icon={<ArrowHookUpLeft20Regular />} disabled={off} onClick={swap}>Cambiar de slot</Button>
        </Tool>
        <Tool title="Volcado completo (16 MB)" text="Copia exacta de toda la flash: bootloader, particiones, ajustes y ambos slots. Tarda unos 25 minutos.">
          <Button icon={<HardDrive20Regular />} disabled={off} onClick={backupFull}>Descargar volcado</Button>
        </Tool>
        <Tool danger title="Restaurar volcado completo" text="Sobrescribe toda la flash con un volcado de 16 MB hecho aquí. Úsalo solo para recuperar el lector.">
          <Button icon={<Warning20Regular />} disabled={off} onClick={() => restoreRef.current.click()}>Elegir volcado…</Button>
          <input ref={restoreRef} type="file" accept=".bin" hidden onChange={(e) => { restore(e.target.files[0]); e.target.value = ''; }} />
        </Tool>
      </div>
    </Section>
  );
}
