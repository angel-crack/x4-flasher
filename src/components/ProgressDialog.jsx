import {
  Dialog, DialogBody, DialogContent, DialogSurface, DialogTitle, ProgressBar, Field, Text,
  makeStyles, mergeClasses, tokens, Spinner,
} from '@fluentui/react-components';
import { CheckmarkCircle20Filled, Circle20Regular } from '@fluentui/react-icons';
import { fmtBytes } from '../lib/format.js';

const useStyles = makeStyles({
  steps: { listStyle: 'none', padding: 0, margin: '0 0 16px', display: 'flex', flexDirection: 'column', gap: '6px' },
  step: { display: 'flex', gap: '8px', alignItems: 'center', color: tokens.colorNeutralForeground3 },
  running: { color: tokens.colorNeutralForeground1, fontWeight: tokens.fontWeightSemibold },
  done: { color: tokens.colorNeutralForeground2 },
  ok: { color: tokens.colorPaletteGreenForeground1 },
  bar: { transitionDuration: '0.1s', transitionTimingFunction: 'linear' },
});

export default function ProgressDialog({ progress }) {
  const s = useStyles();
  const p = progress;
  const value = p?.total ? p.done / p.total : undefined;
  return (
    <Dialog open={!!p} modalType="alert">
      <DialogSurface>
        {p && (
          <DialogBody>
            <DialogTitle>{p.title}</DialogTitle>
            <DialogContent>
              <ul className={s.steps}>
                {p.steps.map((name, i) => (
                  <li key={i} className={mergeClasses(s.step, i === p.index ? s.running : i < p.index && s.done)}>
                    {i < p.index ? <CheckmarkCircle20Filled className={s.ok} />
                      : i === p.index ? <Spinner size="extra-tiny" /> : <Circle20Regular />}
                    {name}
                  </li>
                ))}
              </ul>
              <Field
                validationState="none"
                validationMessage={p.total ? `${(value * 100).toFixed(1)} % · ${fmtBytes(p.done)} de ${fmtBytes(p.total)}` : 'No desconectes el cable ni cierres esta pestaña.'}
              >
                <ProgressBar value={value} max={1} thickness="large" bar={{ className: s.bar }} />
              </Field>
              {p.total > 0 && <Text size={200}>No desconectes el cable ni cierres esta pestaña.</Text>}
            </DialogContent>
          </DialogBody>
        )}
      </DialogSurface>
    </Dialog>
  );
}
