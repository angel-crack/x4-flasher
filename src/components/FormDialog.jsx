import { useEffect, useState } from 'react';
import {
  Button, Checkbox, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, Dropdown, Field,
  Input, MessageBar, MessageBarBody, Option, Textarea, makeStyles,
} from '@fluentui/react-components';

const useStyles = makeStyles({
  form: { display: 'flex', flexDirection: 'column', gap: '12px' },
  checks: { display: 'flex', flexDirection: 'column' },
});

/**
 * A dialog with a small form. `fields`: [{ key, label, type, options, hint, placeholder, required, show(values) }]
 * where type is text | password | number | textarea | select | checks. `onSubmit(values)` may throw to show an error.
 */
export default function FormDialog({ open, title, fields, initial, submitLabel = 'Guardar', onSubmit, onClose }) {
  const s = useStyles();
  const [values, setValues] = useState(initial || {});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open) { setValues(initial || {}); setError(''); }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps -- a parent redrawing must not wipe what is being typed

  const set = (k, v) => setValues((old) => ({ ...old, [k]: v }));

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await onSubmit(values);
      onClose();
    } catch (err) {
      setError(err.message || String(err));
    } finally {
      setBusy(false);
    }
  };

  if (!open) return null; // fading out would show the next title, or none
  return (
    <Dialog open onOpenChange={(_, d) => { if (!d.open) onClose(); }}>
      <DialogSurface>
        <form onSubmit={submit}>
          <DialogBody>
            <DialogTitle>{title}</DialogTitle>
            <DialogContent className={s.form}>
              {fields.filter((f) => !f.show || f.show(values)).map((f) => (
                <Field key={f.key} label={f.label} hint={f.hint} required={f.required}>
                  {renderInput(f, values[f.key], (v) => set(f.key, v), s)}
                </Field>
              ))}
              {error && <MessageBar intent="error"><MessageBarBody>{error}</MessageBarBody></MessageBar>}
            </DialogContent>
            <DialogActions>
              <Button onClick={onClose}>Cancelar</Button>
              <Button appearance="primary" type="submit" disabled={busy}>{busy ? 'Guardando…' : submitLabel}</Button>
            </DialogActions>
          </DialogBody>
        </form>
      </DialogSurface>
    </Dialog>
  );
}

function renderInput(f, value, onChange, s) {
  switch (f.type) {
    case 'textarea':
      return <Textarea value={value ?? ''} placeholder={f.placeholder} resize="vertical" rows={5} onChange={(_, d) => onChange(d.value)} style={{ fontFamily: 'monospace' }} />;
    case 'number':
      return <Input type="number" value={value ?? ''} onChange={(_, d) => onChange(d.value === '' ? '' : Number(d.value))} />;
    case 'select': {
      const sel = f.options.find((o) => o.value === value);
      return (
        <Dropdown value={sel?.label || ''} selectedOptions={value ? [value] : []} onOptionSelect={(_, d) => onChange(d.optionValue)} placeholder={f.placeholder}>
          {f.options.map((o) => <Option key={o.value} value={o.value}>{o.label}</Option>)}
        </Dropdown>
      );
    }
    case 'checks': {
      const list = value || [];
      if (!f.options.length) return <span>{f.empty || 'Nada para elegir todavía.'}</span>;
      return (
        <div className={s.checks}>
          {f.options.map((o) => (
            <Checkbox key={o.value} label={o.label} checked={list.includes(o.value)}
              onChange={(_, d) => onChange(d.checked ? [...list, o.value] : list.filter((x) => x !== o.value))} />
          ))}
        </div>
      );
    }
    case 'suggest': // free text with ideas
      return (
        <>
          <Input list={`ideas-${f.key}`} maxLength={f.maxLength} value={value ?? ''} placeholder={f.placeholder} onChange={(_, d) => onChange(d.value)} />
          <datalist id={`ideas-${f.key}`}>{f.options.map((o) => <option key={o} value={o} />)}</datalist>
        </>
      );
    default:
      return <Input type={f.type === 'password' ? 'password' : 'text'} value={value ?? ''} placeholder={f.placeholder} onChange={(_, d) => onChange(d.value)} />;
  }
}
