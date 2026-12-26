import { useCallback, useEffect, useState } from 'react';
import {
  Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Field, Input, MessageBar, MessageBarActions,
  MessageBarBody, Spinner, Tab, TabList, Text, makeStyles, tokens,
} from '@fluentui/react-components';
import { Add20Regular, Eye20Regular, PersonCircle24Regular, TabletSpeaker24Regular } from '@fluentui/react-icons';
import ApiExplorer from './ApiExplorer.jsx';
import BooksSection from './BooksSection.jsx';
import DataCatalog from './DataCatalog.jsx';
import OwnApps from './OwnApps.jsx';
import Section from './Section.jsx';
import FormDialog from './FormDialog.jsx';
import ReaderCard from './ReaderCard.jsx';
import ScreensEditor from './ScreensEditor.jsx';
import SleepDesigner from './SleepDesigner.jsx';
import SleepGallery from './SleepGallery.jsx';
import { useApi, useAuth } from '../auth.jsx';
import { useDialog } from './useDialog.jsx';
import { Connections, Sources } from './ConnectionsSections.jsx';

// ?connected=… / ?connectError=… after Auth0 sends the browser back from Connect.
// Read once at load: the page can mount more than once while sign-in settles,
// and the first mount already cleans the address.
const RETURN_PARAMS = new URLSearchParams(window.location.hash.split('?')[1] || '');
function readNotice() {
  const q = RETURN_PARAMS;
  if (q.get('connectError')) return { intent: 'error', text: q.get('connectError') };
  return null;
}
const justConnectedId = () => RETURN_PARAMS.get('connected');

const useStyles = makeStyles({
  list: { display: 'flex', flexDirection: 'column', gap: '12px' },
  row: { display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' },
  muted: { color: tokens.colorNeutralForeground3 },
  code: { fontFamily: tokens.fontFamilyMonospace, fontSize: '28px', letterSpacing: '6px', textAlign: 'center' },
  empty: { display: 'flex', gap: '12px', alignItems: 'center', flexWrap: 'wrap', justifyContent: 'space-between' },
});

// #/devices/<section>
const SECTIONS = [['ver', 'Ver'], ['libros', 'Libros'], ['conexiones', 'Conexiones'], ['datos', 'Datos']];
function firstSection() {
  if (RETURN_PARAMS.get('connected') || RETURN_PARAMS.get('connectError')) return 'conexiones';
  const name = window.location.hash.split('?')[0].split('/')[2];
  return SECTIONS.some(([k]) => k === name) ? name : 'ver';
}

const isTest = (d) => d.model === 'simulado';

export default function DevicesPage() {
  const s = useStyles();
  const auth = useAuth();
  const api = useApi();
  const [devices, setDevices] = useState(null);
  const [apps, setApps] = useState([]);
  const [connections, setConnections] = useState([]);
  const [sources, setSources] = useState([]);
  const [presets, setPresets] = useState([]);
  const [notice, setNotice] = useState(readNotice);
  const [justConnected] = useState(justConnectedId);
  const [error, setError] = useState(null);
  const [pairOpen, setPairOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [renaming, setRenaming] = useState(null);
  const [designing, setDesigning] = useState(null);
  const [section, setSection] = useState(firstSection);
  const [exploring, setExploring] = useState(null);
  const show = (k) => { setSection(k); setNotice(null); };
  const { ask, element: dialog } = useDialog();

  const load = useCallback(async () => {
    try {
      const [d, a, c, src, pr] = await Promise.all([api('devices'), api('apps'), api('connections'), api('sources'), api('presets')]);
      setApps(a);
      setDevices(d);
      setPresets(pr);
      setConnections(c);
      setSources(src);
      setError(null);
    } catch (e) {
      setError(e.message); // what was there stays; an empty list would say "no readers"
    }
  }, [api]);

  useEffect(() => { if (auth.signedIn) load(); }, [auth.signedIn, load]);
  // Battery and last contact stay fresh by themselves.
  useEffect(() => {
    if (!auth.signedIn) return undefined;
    const t = setInterval(() => { if (!document.hidden) api('devices').then(setDevices).catch(() => {}); }, 60000);
    return () => clearInterval(t);
  }, [auth.signedIn, api]);
  // Keeps the address on the section shown (and cleans what Auth0 left in it).
  useEffect(() => { window.history.replaceState({}, '', `${window.location.pathname}#/devices/${section}`); }, [section]);

  if (!auth.available) {
    return (
      <Section icon={<TabletSpeaker24Regular />} title="Tus lectores" description="La gestión de lectores necesita el servidor de eink.negentropix.app.">
        <MessageBar intent="info"><MessageBarBody>{auth.loading ? 'Comprobando el servidor…' : 'Esta copia de la web no tiene servidor (por ejemplo, GitHub Pages). El flasher sí funciona.'}</MessageBarBody></MessageBar>
      </Section>
    );
  }
  if (auth.loading) return <Spinner label="Cargando…" />;
  if (!auth.signedIn) {
    return (
      <Section icon={<PersonCircle24Regular />} title="Inicia sesión" description="Entra con tu cuenta de Negentropix para emparejar y gestionar tus lectores.">
        {auth.error && (
          <MessageBar intent="error"><MessageBarBody>
            <strong>No se pudo iniciar sesión.</strong> {auth.error}
            {/not authorized to access resource server/i.test(auth.error) && <> Revisa en Auth0 que la app tenga acceso de usuario autorizado a la API (APIs → eink API → Application Access).</>}
          </MessageBarBody></MessageBar>
        )}
        <div className={s.row}><Button appearance="primary" onClick={auth.login}>Iniciar sesión</Button></div>
      </Section>
    );
  }

  // No reader yet (or no pairing firmware): the web plays the reader's part.
  const simulate = async () => {
    try {
      const r = await fetch('api/device/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model: 'simulado', firmware: 'navegador' }) });
      const { code } = await r.json();
      const d = await api('devices/claim', { method: 'POST', body: { code, name: 'Lector de prueba' } });
      await load();
      setDesigning({ device: d, gallery: true });
    } catch (e) {
      setError(e.message);
    }
  };

  const saved = async (name) => { await load(); setNotice({ intent: 'success', text: `«${name}» guardado en Datos.` }); };

  const remove = async (d) => {
    const go = await ask({
      title: `¿Olvidar “${d.name}”?`,
      body: <p>Su token deja de funcionar al momento. Para volver a usarlo tendrás que emparejarlo otra vez.</p>,
      actions: [{ label: 'Cancelar', value: false }, { label: 'Olvidar', appearance: 'primary' }],
    });
    if (!go) return;
    try {
      await api(`devices/${d.id}`, { method: 'DELETE' });
      await load();
    } catch (e) { setError(e.message); }
  };

  return (
    <div className={s.list}>
      <TabList selectedValue={section} onTabSelect={(_, d) => show(d.value)} aria-label="Secciones de Lectores">
        {SECTIONS.map(([k, label]) => <Tab key={k} value={k}>{label}</Tab>)}
      </TabList>
        {notice && <MessageBar intent={notice.intent}><MessageBarBody>{notice.text}</MessageBarBody></MessageBar>}
        {error && (
          <MessageBar intent="error">
            <MessageBarBody>{error}</MessageBarBody>
            <MessageBarActions><Button size="small" onClick={load}>Reintentar</Button></MessageBarActions>
          </MessageBar>
        )}

      {section === 'ver' && <Section
        icon={<TabletSpeaker24Regular />}
        title="Tus lectores"
        description="Lo que muestra cada X4: dormido, y cuando abres sus páginas."
        action={<Button appearance="primary" style={{ whiteSpace: 'nowrap' }} icon={<Add20Regular />} onClick={() => setPairOpen(true)}>Emparejar lector</Button>}
      >
        {devices === null ? !error && <Spinner size="tiny" label="Cargando lectores…" />
          : devices.length === 0 ? (
            <div className={s.empty}>
              <div>
                <Text weight="semibold">Todavía no tienes lectores.</Text><br />
                <Text size={200} className={s.muted}>Crea uno de prueba para ver aquí cómo quedarían tus pantallas, sin el X4.</Text>
              </div>
              <Button icon={<Eye20Regular />} onClick={simulate}>Probar sin lector</Button>
            </div>
          ) : [...devices].sort((a, b) => isTest(a) - isTest(b)).map((d) => (
            <ReaderCard key={d.id} device={d} presets={presets}
              onDesign={() => setDesigning({ device: d })} onGallery={() => setDesigning({ device: d, gallery: true })}
              onScreens={() => setEditing(d)} onRename={() => setRenaming(d)} onRemove={() => remove(d)}
              onSaved={(saved) => setDevices((l) => l.map((x) => (x.id === saved.id ? saved : x)))} />
          ))}
        {devices?.length > 0 && !devices.some(isTest) && (
          <Text size={200} className={s.muted}>
            ¿Quieres probar sin tocar tu lector? <Button size="small" appearance="transparent" onClick={simulate}>Crear uno de prueba</Button>
          </Text>
        )}
      </Section>}

      {section === 'libros' && <BooksSection api={api} ask={ask} />}
      {section === 'conexiones' && <>
        <OwnApps api={api} apps={apps} reload={load} ask={ask} setNotice={setNotice} connectEnabled={!!auth.config?.connectEnabled} justConnected={justConnected} />
        <DataCatalog api={api} apps={apps} sources={sources} onSaved={saved} />
        <Connections api={api} connections={connections.filter((c) => !c.app)} sources={sources} reload={load} ask={ask} setNotice={setNotice}
          onExplore={(c) => { setExploring({ id: c.id }); document.getElementById('explorar')?.scrollIntoView({ behavior: 'smooth' }); }} />
        <div id="explorar"><ApiExplorer api={api} connections={connections.filter((c) => !c.app)} start={exploring} onSaved={saved} /></div>
      </>}
      {section === 'datos' && <Sources api={api} apps={apps} connections={connections} sources={sources} devices={devices || []} reload={load} ask={ask} setNotice={setNotice}
        onPlace={(device, add, fresh) => setDesigning({ device, start: { add, fresh } })} />}

      {pairOpen && <PairDialog onClose={(changed) => { setPairOpen(false); if (changed) load(); }} />}
      {editing && <ScreensEditor device={editing} sources={sources} presets={presets} onClose={(changed) => { setEditing(null); if (changed) load(); }} />}
      <FormDialog open={!!renaming} title="Cambiar nombre" fields={[{ key: 'name', label: 'Nombre del lector', required: true }]} initial={{ name: renaming?.name }}
        onSubmit={async (v) => { await api(`devices/${renaming.id}`, { method: 'PATCH', body: { name: v.name } }); await load(); }} onClose={() => setRenaming(null)} />
      {designing?.gallery && (
        <SleepGallery device={designing.device} onChanged={load} onClose={() => setDesigning(null)}
          onEdit={(start) => setDesigning({ device: designing.device, start })} />
      )}
      {designing && !designing.gallery && (
        <SleepDesigner device={designing.device} start={designing.start} sources={sources}
          onGallery={() => setDesigning({ device: designing.device, gallery: true })}
          onClose={(changed) => { setDesigning(null); if (changed) load(); }} />
      )}
      {dialog}
    </div>
  );
}

function PairDialog({ onClose }) {
  const s = useStyles();
  const api = useApi();
  const [code, setCode] = useState('');
  const [name, setName] = useState('Mi X4 Pro');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const claim = async () => {
    setBusy(true);
    try {
      await api('devices/claim', { method: 'POST', body: { code, name } });
      onClose(true);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(_, d) => !d.open && onClose(false)}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>Emparejar un lector</DialogTitle>
          <DialogContent className={s.list}>
            <Text>En el X4 Pro, abre <strong>Más → Pantallas eink</strong>. Verás un código de 6 letras; escríbelo aquí. Caduca a los 10 minutos.</Text>
            <Field label="Código del lector">
              <Input className={s.code} value={code} maxLength={8} onChange={(_, d) => setCode(d.value.toUpperCase())} placeholder="ABC234" />
            </Field>
            <Field label="Nombre"><Input value={name} onChange={(_, d) => setName(d.value)} /></Field>
            {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
          </DialogContent>
          <DialogActions>
            <Button onClick={() => onClose(false)}>Cancelar</Button>
            <Button appearance="primary" disabled={code.length < 4 || busy} onClick={claim}>{busy ? 'Emparejando…' : 'Emparejar'}</Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
