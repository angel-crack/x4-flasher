import { useEffect, useState } from 'react';
import {
  Accordion, AccordionHeader, AccordionItem, AccordionPanel, Badge, Button, Link, MessageBar, MessageBarBody,
  Menu, MenuItem, MenuList, MenuPopover, MenuTrigger, Tab, TabList, Text, makeStyles, mergeClasses, tokens,
} from '@fluentui/react-components';
import { Copy20Regular, PhoneTablet24Filled, Person20Regular, SignOut20Regular } from '@fluentui/react-icons';
import { useAuth } from './auth.jsx';
import DevicesPage from './components/DevicesPage.jsx';
import { useFlasher, serialSupported } from './useFlasher.js';
import { useDialog } from './components/useDialog.jsx';
import ConnectCard from './components/ConnectCard.jsx';
import DeviceCard from './components/DeviceCard.jsx';
import InstallCard from './components/InstallCard.jsx';
import ToolsCard from './components/ToolsCard.jsx';
import MonitorCard from './components/MonitorCard.jsx';
import ProgressDialog from './components/ProgressDialog.jsx';

const useStyles = makeStyles({
  page: { backgroundColor: tokens.colorNeutralBackground2, minHeight: '100vh' },
  header: {
    position: 'sticky', top: 0, zIndex: 10, backgroundColor: tokens.colorNeutralBackground1,
    borderBottom: `1px solid ${tokens.colorNeutralStroke2}`,
  },
  headerInner: { maxWidth: '920px', margin: '0 auto', padding: '12px 20px', display: 'flex', alignItems: 'center', gap: '12px', '@media (max-width: 720px)': { padding: '8px 12px', gap: '6px' } },
  brand: { display: 'flex', flexDirection: 'column', lineHeight: 1.2 },
  nav: { flex: 1, display: 'flex', justifyContent: 'center', '@media (max-width: 720px)': { justifyContent: 'flex-start' } },
  // What a phone's header has no room for (USB does not work there either).
  wide: { '@media (max-width: 720px)': { display: 'none' } },
  nowrap: { whiteSpace: 'nowrap', flexShrink: 0 },
  logo: { color: tokens.colorBrandForeground1 },
  main: { maxWidth: '920px', margin: '0 auto', padding: '24px 20px', display: 'flex', flexDirection: 'column', gap: '16px' },
  muted: { color: tokens.colorNeutralForeground3 },
  log: {
    margin: 0, padding: '12px', maxHeight: '320px', overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all',
    backgroundColor: '#111', color: '#d6d6d6', borderRadius: tokens.borderRadiusLarge,
    fontFamily: tokens.fontFamilyMonospace, fontSize: '12px',
  },
  footer: { maxWidth: '920px', margin: '0 auto', padding: '8px 20px 40px' },
});

export default function App() {
  const s = useStyles();
  const f = useFlasher();
  const { ask, element: dialog } = useDialog();
  const [page, setPage] = useState(() => (window.location.hash.startsWith('#/devices') || window.location.search.includes('error=') ? 'devices' : 'flasher'));
  const go = (p) => { setPage(p); window.history.replaceState({}, '', p === 'devices' ? '#/devices' : '#/'); };

  return (
    <div className={s.page}>
      <header className={s.header}>
        <div className={s.headerInner}>
          <PhoneTablet24Filled className={s.logo} />
          <div className={s.brand}>
            <Text weight="semibold" size={400}>eink</Text>
            <Text size={200} className={mergeClasses(s.muted, s.wide)}>Tu Xteink X4 Pro · negentropix.app</Text>
          </div>
          <div className={s.nav}>
            <TabList selectedValue={page} onTabSelect={(_, d) => go(d.value)}>
              <Tab value="flasher">Flasher</Tab>
              <Tab value="devices">Lectores</Tab>
            </TabList>
          </div>
          <Badge className={mergeClasses(s.nowrap, s.wide)} appearance={f.connected ? 'filled' : 'outline'} color={f.connected ? 'success' : 'informative'}>
            {f.connected ? `USB · ${f.device.info.chip}` : f.monitorOpen ? 'Monitor abierto' : 'USB sin conectar'}
          </Badge>
          <UserMenu />
        </div>
      </header>

      <main className={s.main}>
        {!serialSupported && (
          <MessageBar intent="warning"><MessageBarBody>
            Este navegador no puede hablar con el lector por USB. Abre esta página en <strong>Chrome</strong> o <strong>Edge</strong> en un ordenador.
          </MessageBarBody></MessageBar>
        )}
        {page === 'devices' ? <DevicesPage /> : (
          <>
            <ConnectCard f={f} />
            {f.device && <DeviceCard f={f} />}
            <InstallCard f={f} ask={ask} />
            <ToolsCard f={f} ask={ask} />
            <MonitorCard f={f} />
          </>
        )}
        <Accordion collapsible>
          <AccordionItem value="log">
            <AccordionHeader>Registro técnico</AccordionHeader>
            <AccordionPanel>
              <Button size="small" appearance="subtle" icon={<Copy20Regular />} onClick={() => navigator.clipboard.writeText(f.log.join('\n'))}>Copiar</Button>
              <pre className={s.log}>{f.log.join('\n') || 'Sin actividad todavía.'}</pre>
            </AccordionPanel>
          </AccordionItem>
        </Accordion>
      </main>

      <footer className={s.footer}>
        <Text size={200} className={s.muted}>
          Basado en el flujo OTA de <Link href="https://github.com/crosspoint-reader/crosspoint-tools" target="_blank">crosspoint-tools</Link> (MIT)
          y <Link href="https://github.com/espressif/esptool-js" target="_blank">esptool-js</Link> (Apache-2.0). Úsalo bajo tu responsabilidad.
        </Text>
      </footer>

      <ProgressDialog progress={f.progress} />
      {dialog}
      <ErrorDialog f={f} />
    </div>
  );
}

function ErrorDialog({ f }) {
  // Errors get their own dialog so they never collide with a confirm.
  const { ask, element } = useDialog();
  const { error, clearError } = f;
  useEffect(() => {
    if (!error) return;
    clearError();
    ask({ title: 'Algo salió mal', body: <><p>{error}</p><p>Revisa el registro técnico al final de la página para más detalles.</p></> });
  }, [error, clearError, ask]);
  return element;
}

function UserMenu() {
  const s = useStyles();
  const auth = useAuth();
  if (!auth.available || auth.loading) return null;
  if (!auth.signedIn) return <Button appearance="subtle" icon={<Person20Regular />} onClick={auth.login}>Entrar</Button>;
  return (
    <Menu>
      <MenuTrigger disableButtonEnhancement>
        <Button appearance="subtle" icon={<Person20Regular />} aria-label={`Cuenta: ${auth.user?.name}`}><span className={s.wide}>{auth.user?.name}{auth.dev ? ' (dev)' : ''}</span></Button>
      </MenuTrigger>
      <MenuPopover>
        <MenuList>
          <MenuItem icon={<SignOut20Regular />} onClick={auth.logout}>Cerrar sesión</MenuItem>
        </MenuList>
      </MenuPopover>
    </Menu>
  );
}
