import { useEffect, useRef, useState } from 'react';
import { Button, Checkbox, makeStyles, tokens } from '@fluentui/react-components';
import { Delete20Regular, WindowConsole20Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';
import { serialSupported } from '../useFlasher.js';

const useStyles = makeStyles({
  row: { display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' },
  console: {
    margin: 0, padding: '12px', maxHeight: '360px', overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all',
    backgroundColor: '#111', color: '#d6d6d6', borderRadius: tokens.borderRadiusLarge,
    fontFamily: tokens.fontFamilyMonospace, fontSize: '12px', lineHeight: '1.45',
  },
});

export default function MonitorCard({ f }) {
  const s = useStyles();
  const [auto, setAuto] = useState(true);
  const ref = useRef(null);
  useEffect(() => { if (auto && ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [f.monitorText, auto]);
  return (
    <Section num={5} title="Monitor serie" description="Lee los logs de tu firmware mientras el lector está encendido normalmente. Útil para depurar.">
      <div className={s.row}>
        <Button icon={<WindowConsole20Regular />} disabled={!serialSupported || f.connected || f.busy}
          onClick={() => (f.monitorOpen ? f.stopMonitor() : f.startMonitor(false))}>
          {f.monitorOpen ? 'Cerrar monitor' : 'Abrir monitor'}
        </Button>
        <Button appearance="subtle" icon={<Delete20Regular />} onClick={f.clearMonitor}>Limpiar</Button>
        <Checkbox label="Autoscroll" checked={auto} onChange={(_, d) => setAuto(!!d.checked)} />
      </div>
      {(f.monitorOpen || f.monitorText) && <pre ref={ref} className={s.console}>{f.monitorText || 'Esperando datos…'}</pre>}
    </Section>
  );
}
