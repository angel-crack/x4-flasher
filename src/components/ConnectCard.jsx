import { useState } from 'react';
import {
  Accordion, AccordionHeader, AccordionItem, AccordionPanel, Button, Checkbox, makeStyles,
} from '@fluentui/react-components';
import { PlugConnected20Regular, PlugDisconnected20Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';
import { serialSupported } from '../useFlasher.js';

const useStyles = makeStyles({
  row: { display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap' },
  list: { margin: '0', paddingLeft: '20px', lineHeight: '1.6' },
});

export default function ConnectCard({ f }) {
  const s = useStyles();
  const [allPorts, setAllPorts] = useState(false);
  return (
    <Section num={1} title="Conecta el lector" description="Conecta el X4 Pro por USB-C y pulsa el botón. El navegador te pedirá elegir el puerto.">
      <div className={s.row}>
        {f.connected ? (
          <Button icon={<PlugDisconnected20Regular />} onClick={() => f.disconnect(true)} disabled={f.busy}>Desconectar</Button>
        ) : (
          <Button appearance="primary" size="large" icon={<PlugConnected20Regular />} onClick={() => f.connect(allPorts)} disabled={!serialSupported || f.busy}>
            Conectar dispositivo
          </Button>
        )}
        <Checkbox label="Mostrar todos los puertos" checked={allPorts} onChange={(_, d) => setAllPorts(!!d.checked)} />
      </div>
      <Accordion collapsible>
        <AccordionItem value="help">
          <AccordionHeader size="small">¿No aparece el puerto o no conecta?</AccordionHeader>
          <AccordionPanel>
            <ol className={s.list}>
              <li>Usa un cable USB-C <strong>de datos</strong> (algunos solo cargan).</li>
              <li>El lector debe estar <strong>encendido</strong>. Con CrossInk o el firmware de fábrica, la web lo pasa sola a modo descarga; la pantalla no cambia, es normal.</li>
              <li>Si sigue sin responder (por ejemplo, tras un firmware que no arranca), desconecta el cable, mantén pulsado el botón de encendido hasta que se apague, vuelve a conectar y prueba otra vez.</li>
              <li>Elige el puerto <code>USB JTAG/serial debug unit</code> (Espressif).</li>
              <li>Cierra cualquier otro programa que use el puerto (Arduino IDE, monitor de PlatformIO…).</li>
            </ol>
          </AccordionPanel>
        </AccordionItem>
      </Accordion>
    </Section>
  );
}
