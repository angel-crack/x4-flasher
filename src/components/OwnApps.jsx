import { useEffect, useRef, useState } from 'react';
import { Badge, Button, Menu, MenuItem, MenuList, MenuPopover, MenuTrigger, Switch, Text, makeStyles, tokens } from '@fluentui/react-components';
import { Apps24Regular, MoreHorizontal20Regular, PlugDisconnected20Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';

const useStyles = makeStyles({
  row: { display: 'flex', alignItems: 'center', gap: '14px', padding: '14px 0', borderTop: `1px solid ${tokens.colorNeutralStroke2}`, ':first-child': { borderTop: 'none', paddingTop: 0 } },
  mark: {
    width: '40px', height: '40px', flexShrink: 0, display: 'grid', placeItems: 'center', borderRadius: tokens.borderRadiusLarge,
    color: '#fff', fontWeight: tokens.fontWeightSemibold, fontSize: tokens.fontSizeBase500,
  },
  main: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: '2px', overflowWrap: 'anywhere' },
  muted: { color: tokens.colorNeutralForeground3 },
  bad: { color: tokens.colorPaletteRedForeground1 },
});
const COLOR = { negentropix: '#2f5fd0', mylife: '#b4501e', rally: '#2b7a3d' };

/** The Negentropix Systems apps: always here, off until switched on. */
export default function OwnApps({ api, apps, reload, ask, setNotice, connectEnabled, justConnected }) {
  const s = useStyles();
  const [busy, setBusy] = useState(null);
  const told = useRef(false);

  // Back from signing in: say which one is on now.
  useEffect(() => {
    const app = apps.find((a) => a.on && a.connectionId === justConnected);
    if (!app || told.current) return;
    told.current = true;
    setNotice({ intent: 'success', text: `${app.name} está encendida. Abajo tienes los datos que puedes usar.` });
  }, [apps, justConnected, setNotice]);

  const run = async (key, fn) => {
    setBusy(key);
    try { await fn(); } catch (e) { setNotice({ intent: 'error', text: e.message }); }
    setBusy(null);
  };
  const turn = (a, on) => run(a.key, async () => {
    const now = await api(`apps/${a.key}`, { method: 'PUT', body: { on } });
    if (on && !now.on) { // the first time, the person authorizes it with their account
      const { url } = await api(`connections/${now.connectionId}/connect`, { method: 'POST' });
      window.location.href = url;
      return;
    }
    setNotice(null);
    await reload();
  });
  const forget = async (a) => {
    if (!await ask({
      title: `¿Quitar el permiso de ${a.name}?`, body: 'Se apaga y eink olvida tu autorización. Para encenderla otra vez tendrás que entrar con tu cuenta.',
      actions: [{ label: 'Cancelar', value: false }, { label: 'Quitar permiso', appearance: 'primary' }],
    })) return;
    run(a.key, async () => { await api(`connections/${a.connectionId}/disconnect`, { method: 'POST' }); await reload(); });
  };

  return (
    <Section icon={<Apps24Regular />} title="Tus apps" description="Las apps de Negentropix Systems. Enciende las que quieras usar en tus lectores; apagada, eink no lee nada de ella.">
      <div>
        {apps.map((a) => (
          <div key={a.key} className={s.row} data-app={a.key}>
            <span className={s.mark} style={{ backgroundColor: COLOR[a.key] || '#555', opacity: a.on ? 1 : 0.45 }} aria-hidden>{a.name[0]}</span>
            <div className={s.main}>
              <Text weight="semibold">{a.name}</Text>
              <Text size={200} className={s.muted}>{a.description}</Text>
              {a.on && a.account && <Text size={200} className={s.muted}>{a.account}</Text>}
              {a.lastError && <Text size={200} className={s.bad}>{a.lastError}</Text>}
            </div>
            {a.authorized && (
              <Menu>
                <MenuTrigger disableButtonEnhancement><Button appearance="subtle" icon={<MoreHorizontal20Regular />} aria-label={`Opciones de ${a.name}`} /></MenuTrigger>
                <MenuPopover><MenuList><MenuItem icon={<PlugDisconnected20Regular />} onClick={() => forget(a)}>Quitar permiso</MenuItem></MenuList></MenuPopover>
              </Menu>
            )}
            {a.soon ? <Badge appearance="tint" color="informative" style={{ whiteSpace: 'nowrap' }}>Próximamente</Badge>
              : <Switch checked={a.on} disabled={!!busy || (!a.on && !a.authorized && !connectEnabled)} aria-label={`Usar ${a.name}`} onChange={(_, d) => turn(a, d.checked)} />}
          </div>
        ))}
        {!connectEnabled && <Text size={200} className={s.muted}>Este servidor aún no puede pedir permiso con tu cuenta.</Text>}
      </div>
    </Section>
  );
}
