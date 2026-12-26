import { useState } from 'react';
import { Badge, Button, MessageBar, MessageBarBody, Text, Tooltip, makeStyles, tokens } from '@fluentui/react-components';
import { Copy20Regular, TabletSpeaker24Regular } from '@fluentui/react-icons';
import Section from './Section.jsx';

const useStyles = makeStyles({
  grid: { display: 'grid', gridTemplateColumns: 'max-content minmax(0, 1fr) auto', gap: '6px 14px', alignItems: 'center', maxWidth: '520px' },
  value: { fontFamily: tokens.fontFamilyMonospace, overflowWrap: 'anywhere' },
  steps: { margin: 0, paddingLeft: '20px', lineHeight: '24px' },
  muted: { color: tokens.colorNeutralForeground3 },
  row: { display: 'flex', gap: '8px', flexWrap: 'wrap' },
});

/** The code with which a reader browses this library and downloads from it. */
export default function CatalogAccess({ api, ask, catalog, onChanged }) {
  const s = useStyles();
  const [code, setCode] = useState(null); // only right after making it: the server keeps just its hash
  const [error, setError] = useState(null);

  const run = async (fn) => { try { await fn(); setError(null); await onChanged(); } catch (e) { setError(e.message); } };
  const make = async () => {
    if (catalog.active && !await ask({
      title: '¿Crear un código nuevo?', body: 'El anterior deja de funcionar y tendrás que cambiarlo en el lector.',
      actions: [{ label: 'Cancelar', value: false }, { label: 'Crear', appearance: 'primary' }],
    })) return;
    run(async () => setCode((await api('library/access', { method: 'POST' })).code));
  };
  const drop = async () => {
    if (!await ask({
      title: '¿Quitar el acceso del lector?', body: 'Ya no podrá ver ni descargar tus libros. Los que tiene se quedan.',
      actions: [{ label: 'Cancelar', value: false }, { label: 'Quitar', appearance: 'primary' }],
    })) return;
    run(async () => { await api('library/access/code', { method: 'DELETE' }); setCode(null); });
  };

  const rows = [['Nombre', 'Mi biblioteca'], ['URL', catalog.url], ['Usuario', catalog.user], ['Contraseña', code]];
  return (
    <Section icon={<TabletSpeaker24Regular />} title="Descargar en el lector"
      description="El X4 abre tu biblioteca como un catálogo y baja los libros por Wi-Fi."
      action={catalog.active ? <Badge style={{ whiteSpace: 'nowrap' }} appearance="tint" color="success">Código activo</Badge> : undefined}>
      {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
      {code && (
        <>
          <MessageBar intent="info"><MessageBarBody>Apunta la contraseña ahora: no se vuelve a mostrar.</MessageBarBody></MessageBar>
          <div className={s.grid}>
            {rows.map(([k, v]) => [
              <Text key={`${k}k`} className={s.muted}>{k}</Text>, <span key={`${k}v`} className={s.value}>{v}</span>,
              <Tooltip key={`${k}c`} content="Copiar" relationship="label"><Button size="small" appearance="subtle" icon={<Copy20Regular />} aria-label={`Copiar ${k}`} onClick={() => navigator.clipboard.writeText(v)} /></Tooltip>,
            ])}
          </div>
          <ol className={s.steps}>
            <li>En el X4: Más → Ajustes → Conectividad → Servidores OPDS → Agregar servidor. Escribe estos datos, con <strong>https://</strong> incluido.</li>
            <li>Después: Leer → Catálogos OPDS → Mi biblioteca → Para el lector.</li>
          </ol>
          <Text size={200} className={s.muted}>Para no teclear en el lector, abre su página web de transferencia desde un ordenador en la misma Wi-Fi y pégalos en sus ajustes.</Text>
        </>
      )}
      {!code && (catalog.active
        ? <Text className={s.muted}>{catalog.lastUsedAt ? `El lector entró por última vez el ${new Date(catalog.lastUsedAt).toLocaleString('es', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}.` : 'El lector aún no ha entrado con este código.'} En el X4: Leer → Catálogos OPDS → Mi biblioteca.</Text>
        : <Text>Crea un código y escríbelo una sola vez en el lector.</Text>)}
      <div className={s.row}>
        <Button appearance={catalog.active ? 'secondary' : 'primary'} onClick={make}>{catalog.active ? 'Crear otro código' : 'Crear código'}</Button>
        {catalog.active && <Button appearance="subtle" onClick={drop}>Quitar acceso</Button>}
      </div>
    </Section>
  );
}
