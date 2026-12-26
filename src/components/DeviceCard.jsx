import {
  Accordion, AccordionHeader, AccordionItem, AccordionPanel, Badge, Button, Card, MessageBar, MessageBarBody,
  Table, TableBody, TableCell, TableHeader, TableHeaderCell, TableRow, Text, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import { ArrowSync20Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';
import { hex, otaStateName } from '../lib/esp.js';
import { describeImage, fmtBytes } from '../lib/format.js';

const useStyles = makeStyles({
  kv: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))', gap: '12px 20px', margin: 0 },
  dt: { color: tokens.colorNeutralForeground3, fontSize: tokens.fontSizeBase200, textTransform: 'uppercase', letterSpacing: '.04em' },
  dd: { margin: 0, fontWeight: tokens.fontWeightSemibold, overflowWrap: 'anywhere' },
  slots: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: '12px' },
  slot: { padding: '14px', gap: '4px' },
  active: { outline: `2px solid ${tokens.colorBrandStroke1}` },
  top: { display: 'flex', justifyContent: 'space-between', alignItems: 'center' },
  muted: { color: tokens.colorNeutralForeground3 },
  mono: { fontFamily: tokens.fontFamilyMonospace },
});

export default function DeviceCard({ f }) {
  const s = useStyles();
  const d = f.device;
  // Without a reader the step stays in its place, so the numbers never skip.
  if (!d) {
    return (
      <Section num={2} title="Tu dispositivo" description="Al conectar el lector verás aquí su chip, el firmware instalado y los dos slots.">
        <Text className={s.muted}>{f.connected || f.busy ? 'Leyendo el lector…' : 'Ningún lector conectado todavía.'}</Text>
      </Section>
    );
  }
  const i = d.info;
  const info = [
    ['Chip', i.description], ['MAC', i.mac], ['Flash', i.flashSize || '?'],
    ['Cristal', i.crystal ? `${i.crystal} MHz` : '?'], ['Características', (i.features || []).join(', ') || '—'],
  ];
  return (
    <Section
      num={2}
      title="Tu dispositivo"
      description="Lo que hay ahora mismo en la memoria del lector."
      action={<Button appearance="subtle" icon={<ArrowSync20Regular />} onClick={f.refresh} disabled={f.busy}>Releer</Button>}
    >
      <dl className={s.kv}>
        {info.map(([k, v]) => <div key={k}><dt className={s.dt}>{k}</dt><dd className={s.dd}>{v}</dd></div>)}
      </dl>
      {i.chip !== 'ESP32-S3' && (
        <MessageBar intent="warning"><MessageBarBody>El chip conectado es {i.chip}, pero el X4 Pro usa ESP32-S3. Comprueba que eliges firmware para este dispositivo.</MessageBarBody></MessageBar>
      )}
      <MessageBar intent={d.factoryLayout ? 'success' : 'info'}>
        <MessageBarBody>
          {d.factoryLayout
            ? 'Tabla de particiones de fábrica del X4 Pro (slots de 7,9 MB). Lista para instalar.'
            : 'Tabla de particiones personalizada. Se instalará respetando los slots que tiene el lector.'}
        </MessageBarBody>
      </MessageBar>
      <Text weight="semibold">Firmware instalado</Text>
      <div className={s.slots}>
        {d.slots.map((sl, idx) => {
          const active = idx === d.ota.activeApp;
          const L = describeImage(sl, f.catalog || [], f.firmware);
          return (
            <Card key={idx} className={mergeClasses(s.slot, active && s.active)} appearance={active ? 'filled' : 'outline'}>
              <div className={s.top}>
                <Text size={200} className={s.muted}>app{idx} · {hex(sl.offset)} · {fmtBytes(sl.size)}</Text>
                <Badge appearance={active ? 'filled' : 'tint'} color={active ? 'brand' : 'informative'}>{active ? 'En uso' : 'Reserva'}</Badge>
              </div>
              <Text size={400} weight="semibold">{L.name}</Text>
              {L.version && <Text>Versión <strong>{L.version}</strong></Text>}
              {L.note && <Text size={200} className={s.muted}>{L.note}</Text>}
              {sl.length && (
                <Text size={200} className={s.muted}>
                  Imagen {fmtBytes(sl.length)}{sl.md5 && ` · MD5 ${sl.md5.slice(0, 10)}…`}{L.match && ` · coincide con ${L.match}`}
                </Text>
              )}
              {active && d.ota.activeState === 1 && <Badge style={{ alignSelf: 'flex-start' }} color="warning" appearance="tint">Pendiente de verificar</Badge>}
            </Card>
          );
        })}
      </div>
      <Accordion collapsible>
        <AccordionItem value="pt">
          <AccordionHeader size="small">Tabla de particiones · otadata seq {d.ota.activeSeq} ({otaStateName(d.ota.activeState)})</AccordionHeader>
          <AccordionPanel>
            <Table size="small">
              <TableHeader><TableRow>
                <TableHeaderCell>Etiqueta</TableHeaderCell><TableHeaderCell>Tipo</TableHeaderCell>
                <TableHeaderCell>Offset</TableHeaderCell><TableHeaderCell>Tamaño</TableHeaderCell>
              </TableRow></TableHeader>
              <TableBody>
                {d.partitions.map((p) => (
                  <TableRow key={p.offset}>
                    <TableCell>{p.label}</TableCell><TableCell>{p.type}</TableCell>
                    <TableCell className={s.mono}>{hex(p.offset)}</TableCell><TableCell>{fmtBytes(p.size)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </AccordionPanel>
        </AccordionItem>
      </Accordion>
    </Section>
  );
}
