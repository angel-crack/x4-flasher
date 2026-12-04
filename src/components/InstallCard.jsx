import { useRef, useState } from 'react';
import {
  Badge, Button, Card, Input, MessageBar, MessageBarBody, MessageBarTitle, Radio, RadioGroup, Spinner,
  Tab, TabList, Text, makeStyles, tokens, mergeClasses,
} from '@fluentui/react-components';
import { ArrowDownload20Regular, ArrowUpload24Regular, Flash20Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';
import { fmtBytes } from '../lib/format.js';

const useStyles = makeStyles({
  list: { display: 'flex', flexDirection: 'column', gap: '8px' },
  item: { padding: '10px 14px', cursor: 'pointer', width: '100%', boxSizing: 'border-box' },
  itemRow: { display: 'flex', alignItems: 'center', gap: '10px' },
  itemMeta: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' },
  muted: { color: tokens.colorNeutralForeground3 },
  drop: {
    display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '6px', padding: '28px', cursor: 'pointer', textAlign: 'center',
    border: `2px dashed ${tokens.colorNeutralStroke1}`, borderRadius: tokens.borderRadiusXLarge,
  },
  over: { border: `2px dashed ${tokens.colorBrandStroke1}`, backgroundColor: tokens.colorBrandBackground2 },
  row: { display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' },
  grow: { flex: 1, minWidth: '240px' },
  panel: { paddingTop: '6px' },
});

export default function InstallCard({ f, ask }) {
  const s = useStyles();
  const [tab, setTab] = useState('catalog');
  const [over, setOver] = useState(false);
  const [url, setUrl] = useState('');
  const [selected, setSelected] = useState('');
  const fileRef = useRef(null);
  const fw = f.firmware;

  const readFile = async (file) => file && f.chooseFirmware(new Uint8Array(await file.arrayBuffer()), file.name);

  const pickBuild = (file) => {
    setSelected(file);
    f.fetchFirmware(new URL(file, new URL('firmware/', window.location.href)).href, file);
  };

  const ready = f.connected && fw && !fw.loading && !fw.error && !f.busy;
  const target = f.device ? `app${f.device.ota.inactiveApp}` : null;

  const onInstall = async () => {
    const go = await ask({
      title: '¿Instalar este firmware?',
      body: (
        <>
          <p><strong>{fw.title}</strong> ({fw.name}) se escribirá en <strong>{target}</strong>.</p>
          <p>El firmware actual queda en app{f.device.ota.activeApp} como reserva. Ajustes, libros y bootloader no se tocan.</p>
        </>
      ),
      actions: [{ label: 'Cancelar', value: false }, { label: 'Instalar', appearance: 'primary' }],
    });
    if (!go) return;
    const r = await f.install();
    if (r) {
      ask({
        title: '¡Firmware instalado!',
        body: (
          <>
            <p>Para arrancarlo:</p>
            <ol><li>Desconecta y vuelve a conectar el cable USB.</li><li>Mantén pulsado el botón de encendido hasta que el lector arranque.</li></ol>
            <p>Si el firmware no consigue arrancar, el bootloader vuelve solo al anterior.</p>
          </>
        ),
      });
    }
  };

  return (
    <Section
      num={3}
      title="Instalar firmware"
      description="Se escribe en el slot que no está en uso. Tus ajustes, libros y el bootloader no se tocan, y si el nuevo firmware no arranca, el lector vuelve solo al anterior."
    >
      <TabList selectedValue={tab} onTabSelect={(_, d) => setTab(d.value)}>
        <Tab value="catalog">Mis builds</Tab>
        <Tab value="file">Archivo .bin</Tab>
        <Tab value="url">Desde URL</Tab>
      </TabList>

      <div className={s.panel}>
        {tab === 'catalog' && (
          f.catalog === null ? <Spinner size="tiny" label="Cargando catálogo…" />
            : !f.catalog || !f.catalog.length ? (
              <MessageBar><MessageBarBody>
                Todavía no hay builds publicados. Cuando GitHub Actions compile tu firmware aparecerá aquí; mientras, usa la pestaña <em>Archivo .bin</em>.
              </MessageBarBody></MessageBar>
            ) : (
              <RadioGroup value={selected} onChange={(_, d) => pickBuild(d.value)} className={s.list}>
                {f.catalog.map((b, i) => (
                  <Card key={b.file} className={s.item} appearance={selected === b.file ? 'filled-alternative' : 'outline'} onClick={() => pickBuild(b.file)}>
                    <div className={s.itemRow}>
                      <Radio value={b.file} />
                      <div className={s.itemMeta}>
                        <Text weight="semibold">{b.name} {b.version && <span className={s.muted}>{b.version}</span>}</Text>
                        <Text size={200} className={s.muted}>{[b.date, b.size && fmtBytes(b.size), b.notes].filter(Boolean).join(' · ')}</Text>
                      </div>
                      {i === 0 && <Badge appearance="tint" color="brand">Último</Badge>}
                    </div>
                  </Card>
                ))}
              </RadioGroup>
            )
        )}

        {tab === 'file' && (
          <label
            className={mergeClasses(s.drop, over && s.over)}
            onDragOver={(e) => { e.preventDefault(); setOver(true); }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); readFile(e.dataTransfer.files[0]); }}
          >
            <input ref={fileRef} type="file" accept=".bin,application/octet-stream" hidden
              onChange={(e) => { readFile(e.target.files[0]); e.target.value = ''; }} />
            <ArrowUpload24Regular />
            <Text weight="semibold">Suelta aquí el firmware .bin</Text>
            <Text size={200} className={s.muted}>o haz clic para elegirlo (por ejemplo <code>.pio/build/x4-pro/firmware.bin</code>)</Text>
          </label>
        )}

        {tab === 'url' && (
          <div className={s.list}>
            <div className={s.row}>
              <Input className={s.grow} type="url" placeholder="https://…/firmware.bin" value={url} onChange={(_, d) => setUrl(d.value)} />
              <Button icon={<ArrowDownload20Regular />} disabled={!url.trim()} onClick={() => f.fetchFirmware(url.trim(), url.trim().split('/').pop() || 'firmware.bin')}>Descargar</Button>
            </div>
            <Text size={200} className={s.muted}>El servidor debe permitir CORS (GitHub Pages sí; las descargas directas de GitHub Releases no).</Text>
          </div>
        )}
      </div>

      {fw && (fw.loading ? <Spinner size="tiny" label={`Descargando ${fw.name}…`} /> : (
        <MessageBar intent={fw.error ? 'error' : 'success'} layout="multiline">
          <MessageBarBody>
            <MessageBarTitle>{fw.error ? fw.name : fw.title}</MessageBarTitle>
            {fw.error || `${fw.name} · ${fmtBytes(fw.data.length)} · ${fw.chip || 'chip sin indicar'} · imagen verificada`}
          </MessageBarBody>
        </MessageBar>
      ))}

      <div className={s.row}>
        <Button appearance="primary" size="large" icon={<Flash20Regular />} disabled={!ready} onClick={onInstall}>
          {ready && target ? `Instalar en ${target}` : 'Instalar'}
        </Button>
        <Text size={200} className={s.muted}>
          {!f.connected ? 'Conecta el lector y elige un firmware.'
            : !fw ? 'Elige un firmware.'
              : fw.error ? 'Este archivo no se puede instalar.'
                : `Se instalará en ${target}; el firmware actual queda como reserva.`}
        </Text>
      </div>
    </Section>
  );
}
