import { useCallback, useEffect, useRef, useState } from 'react';
import {
  X4Session, ESPRESSIF_VID, validateImage, assertAppImage, parseAppDesc, imageChipName, md5, toHexStr,
} from './lib/esp.js';
import { EXPECTED_CHIP, KNOWN_PROJECTS, describeImage } from './lib/format.js';

export const serialSupported = typeof navigator !== 'undefined' && 'serial' in navigator;

/**
 * All device state and actions. UI components only call these actions and
 * render the state; nothing here knows about Fluent.
 */
export function useFlasher() {
  const sessionRef = useRef(null);
  const portRef = useRef(null);
  const monitorRef = useRef(null);
  const busyRef = useRef(false);

  const [log, setLog] = useState([]);
  const [device, setDevice] = useState(null); // { info, partitions, factoryLayout, slots, ota }
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(null); // { title, steps, index, done, total, failed }
  const [error, setError] = useState(null);
  const [catalog, setCatalog] = useState(null); // null = loading, [] = empty, false = none published
  const [firmware, setFirmware] = useState(null); // { data, name, title, md5, desc, chip, error }
  const [monitorOpen, setMonitorOpen] = useState(false);
  const [monitorText, setMonitorText] = useState('');

  const clearError = useCallback(() => setError(null), []);

  const addLog = useCallback((msg) => {
    setLog((l) => [...l.slice(-800), `[${new Date().toLocaleTimeString()}] ${msg}`]);
  }, []);

  // --- Progress ------------------------------------------------------------

  const step = useCallback((name) => {
    addLog(name);
    setProgress((p) => {
      if (!p) return p;
      let index = p.steps.indexOf(name);
      const steps = [...p.steps];
      if (index < 0) { index = Math.min(p.index + 1, steps.length - 1); steps[index] = name; }
      return { ...p, steps, index, done: 0, total: 0 };
    });
  }, [addLog]);

  // Flash reads report every 256-byte packet (hundreds per second). Rendering
  // each one restarts the bar's CSS transition from its eased start, so the bar
  // crawls while the text races ahead. Cap updates at ~10 per second.
  const lastPct = useRef(0);
  const pct = useCallback((done, total) => {
    const now = performance.now();
    if (done < total && now - lastPct.current < 100) return;
    lastPct.current = now;
    setProgress((p) => (p ? { ...p, done, total } : p));
  }, []);

  const run = useCallback(async (title, steps, fn) => {
    if (busyRef.current) return undefined;
    busyRef.current = true;
    setBusy(true);
    setProgress({ title, steps, index: -1, done: 0, total: 0 });
    try {
      const result = await fn();
      setProgress(null);
      return result;
    } catch (err) {
      addLog(`ERROR: ${err.message || err}`);
      console.error(err);
      setProgress(null);
      setError(err.message || String(err));
      return undefined;
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }, [addLog]);

  // --- Device ----------------------------------------------------------------

  const loadDevice = useCallback(async () => {
    const s = sessionRef.current;
    const { partitions, factoryLayout } = await s.readPartitions();
    const { ota } = await s.readOtadata();
    const slots = [];
    for (const i of [0, 1]) slots.push({ ...(await s.identifySlot(i)), ...s.layout.slots[i] });
    slots.forEach((sl, i) => addLog(`app${i}: ${sl.desc ? `${sl.desc.project} ${sl.desc.version}` : sl.empty ? 'vacío' : 'sin descripción'}${i === ota.activeApp ? ' (activo)' : ''}`));
    setDevice({ info: s.info, partitions, factoryLayout, slots, ota });
  }, [addLog]);

  const pickPort = (allPorts) =>
    navigator.serial.requestPort(allPorts ? {} : { filters: [{ usbVendorId: ESPRESSIF_VID }] });

  const disconnect = useCallback(async (reset = true) => {
    const s = sessionRef.current;
    sessionRef.current = null;
    setDevice(null);
    if (s) await s.disconnect({ reset });
    addLog('Desconectado.');
  }, [addLog]);

  const stopMonitor = useCallback(async () => {
    const mon = monitorRef.current;
    if (!mon) return;
    monitorRef.current = null;
    mon.active = false;
    try { await mon.reader?.cancel(); } catch { /* ignore */ }
    try { await mon.port.close(); } catch { /* ignore */ }
    setMonitorOpen(false);
    addLog('Monitor serie cerrado.');
  }, [addLog]);

  const connect = useCallback(async (allPorts) => {
    if (monitorRef.current) await stopMonitor();
    let port;
    try {
      port = await pickPort(allPorts); // must happen inside the click gesture
    } catch (err) {
      if (err.name !== 'NotFoundError') setError(err.message);
      return;
    }
    portRef.current = port;
    const ok = await run('Conectando con el lector', ['Abrir puerto y cargar el stub', 'Leer información del chip', 'Leer particiones y firmware'], async () => {
      step('Abrir puerto y cargar el stub');
      const s = new X4Session(port, { log: addLog });
      sessionRef.current = s;
      try {
        await s.connect();
      } catch (err) {
        sessionRef.current = null;
        try { await port.close(); } catch { /* ignore */ }
        throw new Error(`No se pudo entrar en modo descarga: ${err.message}. Mira la ayuda “¿No aparece el puerto o no conecta?”.`);
      }
      step('Leer información del chip');
      addLog(`Chip: ${s.info.description} · MAC ${s.info.mac}`);
      step('Leer particiones y firmware');
      await loadDevice();
      return true;
    });
    if (!ok && sessionRef.current) await disconnect(false);
  }, [run, step, addLog, loadDevice, disconnect, stopMonitor]);

  const refresh = useCallback(() => run('Releyendo el dispositivo', ['Leer particiones y firmware'], async () => {
    step('Leer particiones y firmware');
    await loadDevice();
  }), [run, step, loadDevice]);

  useEffect(() => {
    if (!serialSupported) return undefined;
    const onDisconnect = (e) => {
      if (sessionRef.current && e.target === portRef.current && !busyRef.current) {
        addLog('El cable USB se ha desconectado.');
        sessionRef.current = null;
        setDevice(null);
      }
    };
    navigator.serial.addEventListener('disconnect', onDisconnect);
    return () => navigator.serial.removeEventListener('disconnect', onDisconnect);
  }, [addLog]);

  // --- Firmware selection ------------------------------------------------------

  const chooseFirmware = useCallback(async (data, name) => {
    const fw = { data, name, desc: parseAppDesc(data), chip: imageChipName(data), md5: toHexStr(md5(data)), error: null };
    try {
      await validateImage(data);
      assertAppImage(data);
      if (fw.chip && fw.chip !== EXPECTED_CHIP && fw.chip !== sessionRef.current?.info.chip) {
        throw new Error(`Este firmware es para ${fw.chip}; el X4 Pro necesita ${EXPECTED_CHIP}.`);
      }
    } catch (err) {
      fw.error = err.message;
    }
    const d = describeImage({ desc: fw.desc, md5: fw.md5 }, catalog || []);
    fw.title = `${d.name}${d.version ? ` ${d.version}` : ''}`;
    setFirmware(fw);
    addLog(`Firmware elegido: ${name}${fw.error ? ` — inválido: ${fw.error}` : ''}`);
  }, [catalog, addLog]);

  const fetchFirmware = useCallback(async (url, name) => {
    setFirmware({ loading: true, name });
    addLog(`Descargando ${url}`);
    try {
      const res = await fetch(url, { cache: 'no-cache' });
      if (!res.ok) throw new Error(`No se pudo descargar (${res.status}).`);
      await chooseFirmware(new Uint8Array(await res.arrayBuffer()), name);
    } catch (err) {
      setFirmware(null);
      setError(`${err.message} Si la URL es de otro dominio, puede que no permita CORS.`);
    }
  }, [chooseFirmware, addLog]);

  useEffect(() => {
    fetch('firmware/manifest.json', { cache: 'no-cache' })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status))))
      .then((m) => setCatalog((m.builds || []).map((b) => ({ ...b, name: KNOWN_PROJECTS[b.name] || b.name }))))
      .catch(() => setCatalog(false));
  }, []);

  // --- Operations --------------------------------------------------------------

  const install = useCallback(async () => {
    const target = device.ota.inactiveApp;
    const steps = ['Leyendo tabla de particiones', 'Leyendo datos OTA', `Escribiendo firmware en app${target}`, 'Activando el nuevo slot', 'Reiniciando'];
    return run('Instalando firmware', steps, async () => {
      const r = await sessionRef.current.installFirmware(firmware.data, { onStep: step, onProgress: pct });
      step('Reiniciando');
      await disconnect(true);
      addLog(`Instalado en app${r.slot}.`);
      return r;
    });
  }, [device, firmware, run, step, pct, disconnect, addLog]);

  const backupActive = useCallback(() => {
    const idx = device.ota.activeApp;
    return run('Respaldando el firmware activo', ['Calcular tamaño de la imagen', `Leer app${idx}`, 'Verificar'], async () => {
      step('Calcular tamaño de la imagen');
      step(`Leer app${idx}`);
      const data = await sessionRef.current.backupSlot(idx, pct);
      step('Verificar');
      return { data, slot: device.slots[idx], idx };
    });
  }, [device, run, step, pct]);

  const backupFull = useCallback(() => run('Volcado completo de la flash', ['Leer 16 MB'], async () => {
    step('Leer 16 MB');
    return sessionRef.current.backupFullFlash(pct);
  }), [run, step, pct]);

  const swap = useCallback(() => run('Cambiando el slot de arranque', ['Leer datos OTA', 'Escribir otadata', 'Reiniciando'], async () => {
    step('Leer datos OTA');
    step('Escribir otadata');
    const r = await sessionRef.current.swapBootSlot();
    step('Reiniciando');
    await disconnect(true);
    return r;
  }), [run, step, disconnect]);

  const restoreFull = useCallback((data) => run('Restaurando volcado completo', ['Escribir 16 MB', 'Reiniciando'], async () => {
    step('Escribir 16 MB');
    await sessionRef.current.restoreFullFlash(data, pct);
    step('Reiniciando');
    await disconnect(true);
    return true;
  }), [run, step, pct, disconnect]);

  // --- Serial monitor ------------------------------------------------------------

  const startMonitor = useCallback(async (allPorts) => {
    let port;
    try { port = await pickPort(allPorts); } catch (err) { if (err.name !== 'NotFoundError') setError(err.message); return; }
    try {
      await port.open({ baudRate: 115200, bufferSize: 65536 });
      // Keep EN/IO0 released so opening the port doesn't reset the reader.
      await port.setSignals({ dataTerminalReady: false, requestToSend: false });
    } catch (err) {
      setError(`No se pudo abrir el puerto: ${err.message}`);
      return;
    }
    const mon = { port, reader: null, active: true };
    monitorRef.current = mon;
    setMonitorOpen(true);
    addLog('Monitor serie abierto (115200).');
    const decoder = new TextDecoder();
    (async () => {
      while (mon.active && port.readable) {
        mon.reader = port.readable.getReader();
        try {
          for (;;) {
            const { value, done } = await mon.reader.read();
            if (done) break;
            const text = decoder.decode(value, { stream: true });
            setMonitorText((t) => (t.length > 200000 ? t.slice(-150000) : t) + text);
          }
        } catch { break; } finally { mon.reader.releaseLock(); }
      }
      if (monitorRef.current === mon) await stopMonitor();
    })();
  }, [addLog, stopMonitor]);

  useEffect(() => {
    const onUnload = (e) => { if (busyRef.current) e.preventDefault(); };
    window.addEventListener('beforeunload', onUnload);
    return () => window.removeEventListener('beforeunload', onUnload);
  }, []);

  return {
    log, device, busy, progress, error, clearError,
    catalog, firmware, monitorOpen, monitorText, clearMonitor: () => setMonitorText(''),
    connected: !!device,
    connect, disconnect, refresh, chooseFirmware, fetchFirmware,
    install, backupActive, backupFull, swap, restoreFull, startMonitor, stopMonitor,
  };
}
