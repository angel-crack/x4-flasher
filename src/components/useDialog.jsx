import { useCallback, useRef, useState } from 'react';
import {
  Button, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle,
} from '@fluentui/react-components';

/**
 * Promise-based dialog: `await ask({ title, body, actions })` resolves with the
 * chosen action's value (false on dismiss). An action can `disabled` itself
 * from a state flag set by the body (e.g. a typed confirmation).
 */
export function useDialog() {
  const [dlg, setDlg] = useState(null);
  const resolver = useRef(null);

  const ask = useCallback((opts) => new Promise((resolve) => {
    resolver.current = resolve;
    setDlg(opts);
  }), []);

  const close = (value) => {
    setDlg(null);
    resolver.current?.(value);
  };

  // Gone at once when answered: left to fade out, it would do so as an empty box.
  const element = dlg && (
    <Dialog open onOpenChange={(_, d) => { if (!d.open) close(false); }}>
      <DialogSurface>
        {dlg && (
          <DialogBody>
            <DialogTitle>{dlg.title}</DialogTitle>
            <DialogContent>{typeof dlg.body === 'function' ? dlg.body() : dlg.body}</DialogContent>
            <DialogActions>
              {(dlg.actions || [{ label: 'Entendido', appearance: 'primary', value: true }]).map((a) => (
                <Button key={a.label} appearance={a.appearance || 'secondary'} onClick={() => (!a.validate || a.validate()) && close(a.value ?? true)}>
                  {a.label}
                </Button>
              ))}
            </DialogActions>
          </DialogBody>
        )}
      </DialogSurface>
    </Dialog>
  );

  return { ask, element };
}
