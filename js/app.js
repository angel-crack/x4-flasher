import {
  X4Session, ESPRESSIF_VID, validateImage, parseAppDesc, imageChipName,
  otaStateName, hex, md5, toHexStr, assertAppImage,
} from './esp.js';

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
const EXPECTED_CHIP = 'ESP32-S3';

const state = {
  port: null,
  session: null,
  busy: false,
  firmware: null, // { data, name, source, desc, chip, error }
  slots: null,
  ota: null,
  monitor: null,
  catalog: [],
};

const KNOWN_PROJECTS = {
  xteink_app: 'Firmware de fábrica Xteink',
  'arduino-lib-builder': 'Firmware Arduino (CrossInk, CrossPoint…)',
};

/** Best label for a slot: a catalog build or the selected file (by MD5), else its app description. */
function slotLabel(sl) {
  if (sl.md5) {
    const b = state.catalog.find((x) => x.md5 === sl.md5);
    if (b) return { name: b.name, version: b.version || '', note: b.notes || b.date || '', match: 'catálogo' };
    if (state.firmware?.md5 === sl.md5) return { name: state.firmware.desc?.project || state.firmware.name, version: '', note: state.firmware.name, match: 'archivo elegido' };
  }
  const d = sl.desc;
  if (!d) return { name: sl.empty ? 'Vacío' : 'Firmware sin descripción', version: '', note: '' };
  const known = KNOWN_PROJECTS[d.project];
  const arduino = d.project === 'arduino-lib-builder';
  return {
    name: known || d.project || 'Firmware',
    version: arduino ? '' : d.version,
    note: arduino ? `Núcleo Arduino ${d.version} · ${d.idf}` : `Compilado ${d.date} ${d.time} · ${d.idf}`,
  };
}

// --- Logging -----------------------------------------------------------------

const logEl = $('#log');
function log(msg) {
  const t = new Date().toLocaleTimeString();
  logEl.textContent += `[${t}] ${msg}\n`;
  logEl.scrollTop = logEl.scrollHeight;
}
$('#btn-copy-log').addEventListener('click', (e) => {
  e.preventDefault();
  navigator.clipboard.writeText(logEl.textContent);
});

// --- Formatting helpers ------------------------------------------------------

const fmtBytes = (n) => n >= 1048576 ? `${(n / 1048576).toFixed(2)} MB` : n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const today = () => new Date().toISOString().slice(0, 10);
const slug = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9.]+/g, '-').replace(/^-|-$/g, '') || 'fw';

function download(data, filename) {
  const url = URL.createObjectURL(new Blob([data], { type: 'application/octet-stream' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

// --- Dialogs -----------------------------------------------------------------

function message(title, html, actions = [{ label: 'Entendido', primary: true }]) {
  return new Promise((resolve) => {
    const dlg = $('#msg');
    $('#msg-title').textContent = title;
    $('#msg-body').innerHTML = html;
    const box = $('#msg-actions');
    box.innerHTML = '';
    for (const a of actions) {
      const b = document.createElement('button');
      b.className = `btn ${a.primary ? 'primary' : ''} ${a.danger ? 'danger solid' : ''}`;
      b.textContent = a.label;
      b.addEventListener('click', () => {
        if (a.validate && !a.validate()) return;
        dlg.close();
        resolve(a.value ?? true);
      });
      box.append(b);
    }
    dlg.addEventListener('cancel', () => resolve(false), { once: true });
    dlg.showModal();
  });
}

const errorBox = (err) => message('Algo salió mal', `<p>${esc(err.message || err)}</p><p class="muted small">Revisa el registro técnico al final de la página para más detalles.</p>`);

const progress = {
  open(title, steps) {
    this.steps = steps;
    this.idx = -1;
    $('#prog-title').textContent = title;
    $('#prog-steps').innerHTML = steps.map((s) => `<li>${esc(s)}</li>`).join('');
    this.pct(null);
    $('#progress').showModal();
  },
  step(name) {
    const lis = $$('#prog-steps li');
    let i = this.steps.indexOf(name);
    if (i < 0) { // dynamic name, e.g. "Escribiendo firmware en app1"
      i = Math.min(this.idx + 1, lis.length - 1);
      lis[i].textContent = name;
    }
    lis.forEach((li, j) => { li.className = j < i ? 'done' : j === i ? 'running' : ''; });
    this.idx = i;
    this.pct(null);
    log(name);
  },
  pct(done, total) {
    const p = total ? Math.min(100, (done / total) * 100) : 0;
    $('#prog-bar').style.width = `${p}%`;
    $('#prog-pct').textContent = total ? `${p.toFixed(1)} % · ${fmtBytes(done)} de ${fmtBytes(total)}` : '';
  },
  finish(ok) {
    $$('#prog-steps li').forEach((li, j) => {
      if (ok) li.className = 'done';
      else if (j === this.idx) li.className = 'failed';
    });
    setTimeout(() => $('#progress').close(), ok ? 400 : 0);
  },
};
$('#progress').addEventListener('cancel', (e) => e.preventDefault()); // no Esc mid-flash

async function run(title, steps, fn) {
  if (state.busy) return;
  state.busy = true;
  refreshButtons();
  progress.open(title, steps);
  try {
    const result = await fn();
    progress.finish(true);
    return result;
  } catch (err) {
    progress.finish(false);
    log(`ERROR: ${err.message || err}`);
    console.error(err);
    await errorBox(err);
    return undefined;
  } finally {
    state.busy = false;
    refreshButtons();
  }
}

// --- Connection ----------------------------------------------------------------

const supported = 'serial' in navigator;
if (!supported) {
  $('#unsupported').hidden = false;
  $('#btn-connect').disabled = true;
  $('#btn-monitor').disabled = true;
}

async function pickPort() {
  const all = $('#opt-allports').checked;
  return navigator.serial.requestPort(all ? {} : { filters: [{ usbVendorId: ESPRESSIF_VID }] });
}

$('#btn-connect').addEventListener('click', async () => {
  if (state.monitor) await stopMonitor();
  let port;
  try {
    port = await pickPort(); // must run inside the click gesture
  } catch (err) {
    if (err.name !== 'NotFoundError') errorBox(err);
    return;
  }
  state.port = port;
  const ok = await run('Conectando con el lector', ['Abrir puerto y cargar el stub', 'Leer información del chip', 'Leer particiones y firmware'], async () => {
    progress.step('Abrir puerto y cargar el stub');
    const s = new X4Session(port, { log });
    state.session = s;
    try {
      await s.connect();
    } catch (err) {
      state.session = null;
      try { await port.close(); } catch { /* ignore */ }
      throw new Error(`No se pudo entrar en modo descarga: ${err.message}. Mira la ayuda “¿No aparece el puerto o no conecta?”.`);
    }
    progress.step('Leer información del chip');
    log(`Chip: ${s.info.description} · MAC ${s.info.mac}`);
    if (s.info.chip !== EXPECTED_CHIP) {
      log(`Aviso: el X4 Pro usa ${EXPECTED_CHIP}, este dispositivo es ${s.info.chip}.`);
    }
    progress.step('Leer particiones y firmware');
    await loadDeviceState();
    return true;
  });
  if (!ok && state.session) await disconnect(false);
  renderConnection();
  if (ok && state.session?.info.chip !== EXPECTED_CHIP) {
    message('¿Es un X4 Pro?', `<p>El chip conectado es <strong>${esc(state.session.info.chip)}</strong>, pero el X4 Pro usa <strong>${EXPECTED_CHIP}</strong>. Puedes seguir, pero comprueba que eliges firmware para este dispositivo.</p>`);
  }
});

$('#btn-disconnect').addEventListener('click', () => disconnect(true));

async function disconnect(reset) {
  const s = state.session;
  state.session = null;
  state.slots = null;
  if (s) await s.disconnect({ reset });
  log('Desconectado.');
  renderConnection();
}

navigator.serial?.addEventListener('disconnect', (e) => {
  if (state.session && e.target === state.port && !state.busy) {
    log('El cable USB se ha desconectado.');
    state.session = null;
    renderConnection();
  }
});

// --- Device state ----------------------------------------------------------------

async function loadDeviceState() {
  const s = state.session;
  const { partitions, factoryLayout } = await s.readPartitions();
  const { ota } = await s.readOtadata();
  const slots = [];
  for (const i of [0, 1]) slots.push({ ...(await s.identifySlot(i)), ...s.layout.slots[i] });
  state.slots = slots;
  state.ota = ota;
  state.partitions = partitions;
  state.factoryLayout = factoryLayout;
  slots.forEach((sl, i) => log(`app${i}: ${sl.desc ? `${sl.desc.project} ${sl.desc.version}` : sl.empty ? 'vacío' : 'sin descripción'}${i === ota.activeApp ? ' (activo)' : ''}`));
  renderDevice();
}

$('#btn-refresh').addEventListener('click', () => run('Releyendo el dispositivo', ['Leer particiones y firmware'], async () => {
  progress.step('Leer particiones y firmware');
  await loadDeviceState();
}));

function renderConnection() {
  const s = state.session;
  $('#conn-pill').textContent = s ? `Conectado · ${s.info.chip}` : 'Sin conectar';
  $('#conn-pill').classList.toggle('on', !!s);
  $('#btn-connect').hidden = !!s;
  $('#btn-disconnect').hidden = !s;
  $('#sec-device').hidden = !s;
  refreshButtons();
}

function renderDevice() {
  const s = state.session;
  const i = s.info;
  const items = [
    ['Chip', i.description],
    ['MAC', i.mac],
    ['Flash', i.flashSize || '?'],
    ['Cristal', i.crystal ? `${i.crystal} MHz` : '?'],
    ['Características', (i.features || []).join(', ') || '—'],
  ];
  $('#dev-info').innerHTML = items.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');

  const note = $('#layout-note');
  note.hidden = false;
  note.className = `banner ${state.factoryLayout ? 'ok' : ''}`;
  note.textContent = state.factoryLayout
    ? 'Tabla de particiones de fábrica del X4 Pro (slots de 7,9 MB). Lista para instalar.'
    : 'Tabla de particiones personalizada. Se instalará respetando los slots que tiene el lector.';

  const ota = state.ota;
  $('#slots').innerHTML = state.slots.map((sl, idx) => {
    const active = idx === ota.activeApp;
    const L = slotLabel(sl);
    const pending = active && ota.activeState === 1;
    return `<div class="slot ${active ? 'active' : ''}">
      <span class="badge ${active ? 'on' : ''}">${active ? 'En uso' : 'Reserva'}</span>
      <div class="muted small">app${idx} · ${hex(sl.offset)} · ${fmtBytes(sl.size)}</div>
      <div class="name">${esc(L.name)}</div>
      ${L.version ? `<div>Versión <strong>${esc(L.version)}</strong></div>` : ''}
      ${L.note ? `<div class="muted small">${esc(L.note)}</div>` : ''}
      ${sl.length ? `<div class="muted small">Imagen ${fmtBytes(sl.length)}${sl.md5 ? ` · MD5 ${sl.md5.slice(0, 10)}…` : ''}${L.match ? ` · coincide con ${L.match}` : ''}</div>` : ''}
      ${pending ? '<div class="row"><span class="badge warn">Pendiente de verificar</span></div>' : ''}
    </div>`;
  }).join('');
  log(`otadata: seq ${ota.activeSeq}, estado ${otaStateName(ota.activeState)}, arranca app${ota.activeApp}`);

  $('#parts tbody').innerHTML = state.partitions.map((p) =>
    `<tr><td>${esc(p.label)}</td><td>${esc(p.type)}</td><td>${hex(p.offset)}</td><td>${fmtBytes(p.size)}</td></tr>`).join('');
  refreshButtons();
}

function refreshButtons() {
  const connected = !!state.session;
  $$('.needs-conn').forEach((b) => { b.disabled = !connected || state.busy; });
  $('#btn-refresh').disabled = state.busy;
  $('#btn-connect').disabled = !supported || state.busy;
  $('#btn-disconnect').disabled = state.busy;
  $('#btn-monitor').disabled = !supported || connected || state.busy;
  const fw = state.firmware;
  const ready = connected && fw && !fw.error && !state.busy;
  $('#btn-install').disabled = !ready;
  const target = state.ota ? `app${state.ota.inactiveApp}` : null;
  $('#btn-install').textContent = ready && target ? `Instalar en ${target}` : 'Instalar';
  $('#install-hint').textContent = !connected
    ? 'Conecta el lector y elige un firmware.'
    : !fw ? 'Elige un firmware.' : fw.error ? 'Este archivo no se puede instalar.' : `Se instalará en ${target}; el firmware actual queda como reserva.`;
}

// --- Firmware selection ------------------------------------------------------------

$$('.tab').forEach((t) => t.addEventListener('click', () => {
  $$('.tab').forEach((x) => x.classList.toggle('active', x === t));
  $$('.tab-panel').forEach((p) => { p.hidden = p.dataset.panel !== t.dataset.tab; });
}));

function fwTitle(fw) {
  const b = state.catalog.find((x) => x.md5 === fw.md5);
  if (b) return `${b.name}${b.version ? ` ${b.version}` : ''}`;
  const L = slotLabel({ desc: fw.desc, empty: false });
  return `${L.name}${L.version ? ` ${L.version}` : ''}`;
}

async function setFirmware(data, name, source) {
  const fw = { data, name, source, desc: parseAppDesc(data), chip: imageChipName(data), md5: toHexStr(md5(data)), error: null };
  try {
    await validateImage(data);
    assertAppImage(data);
    if (fw.chip && fw.chip !== EXPECTED_CHIP && fw.chip !== state.session?.info.chip) {
      throw new Error(`Este firmware es para ${fw.chip}; el X4 Pro necesita ${EXPECTED_CHIP}.`);
    }
  } catch (err) {
    fw.error = err.message;
  }
  state.firmware = fw;
  const box = $('#fw-summary');
  box.hidden = false;
  box.classList.toggle('bad', !!fw.error);
  box.innerHTML = fw.error
    ? `<strong>${esc(name)}</strong><br>${esc(fw.error)}`
    : `<strong>${esc(fwTitle(fw))}</strong>
       <div class="muted small">${esc(name)} · ${fmtBytes(data.length)} · ${esc(fw.chip || 'chip sin indicar')} · imagen verificada ✓</div>`;
  if (state.session && state.slots) renderDevice();
  log(`Firmware elegido: ${name} (${fmtBytes(data.length)})${fw.error ? ` — inválido: ${fw.error}` : ''}`);
  refreshButtons();
}

// File / drag & drop
const drop = $('#drop');
const fileInput = $('#file-input');
fileInput.addEventListener('change', async () => {
  const f = fileInput.files[0];
  if (f) await setFirmware(new Uint8Array(await f.arrayBuffer()), f.name, 'file');
  fileInput.value = '';
});
['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', async (e) => {
  const f = e.dataTransfer.files[0];
  if (f) await setFirmware(new Uint8Array(await f.arrayBuffer()), f.name, 'file');
});

async function fetchBin(url) {
  const res = await fetch(url, { cache: 'no-cache' });
  if (!res.ok) throw new Error(`No se pudo descargar (${res.status}).`);
  return new Uint8Array(await res.arrayBuffer());
}

$('#btn-url').addEventListener('click', async () => {
  const url = $('#url-input').value.trim();
  if (!url) return;
  try {
    log(`Descargando ${url}`);
    await setFirmware(await fetchBin(url), url.split('/').pop() || 'firmware.bin', 'url');
  } catch (err) {
    errorBox(new Error(`${err.message} Si la URL es de otro dominio, puede que no permita CORS.`));
  }
});

// Catalog (firmware/manifest.json, published next to the app)
async function loadCatalog() {
  const box = $('#catalog');
  let manifest;
  try {
    const res = await fetch('firmware/manifest.json', { cache: 'no-cache' });
    if (!res.ok) throw new Error(res.status);
    manifest = await res.json();
  } catch {
    box.innerHTML = '<p class="muted">No hay catálogo publicado todavía. Usa la pestaña <em>Archivo .bin</em>.</p>';
    return;
  }
  const builds = manifest.builds || [];
  builds.forEach((b) => { b.name = KNOWN_PROJECTS[b.name] || b.name; });
  state.catalog = builds;
  if (state.session && state.slots) renderDevice();
  if (!builds.length) {
    box.innerHTML = '<p class="muted">El catálogo está vacío. Cuando GitHub Actions compile tu firmware aparecerá aquí.</p>';
    return;
  }
  box.innerHTML = builds.map((b, i) => `
    <label class="fw-item" data-i="${i}">
      <input type="radio" name="fw">
      <div class="meta">
        <div><strong>${esc(b.name)}</strong> ${b.version ? `<span class="muted">${esc(b.version)}</span>` : ''}</div>
        <div class="muted small">${[b.date, b.size && fmtBytes(b.size), b.notes].filter(Boolean).map(esc).join(' · ')}</div>
      </div>
      ${i === 0 ? '<span class="badge on">Último</span>' : ''}
    </label>`).join('');
  $$('.fw-item').forEach((el) => el.addEventListener('click', async () => {
    $$('.fw-item').forEach((x) => x.classList.toggle('selected', x === el));
    const b = builds[+el.dataset.i];
    try {
      log(`Descargando ${b.file}`);
      $('#fw-summary').hidden = false;
      $('#fw-summary').textContent = 'Descargando…';
      await setFirmware(await fetchBin(new URL(b.file, new URL('firmware/', location.href))), b.file, 'catalog');
    } catch (err) {
      errorBox(err);
    }
  }));
}
loadCatalog();

// --- Install ---------------------------------------------------------------------

$('#btn-install').addEventListener('click', async () => {
  const fw = state.firmware;
  const target = state.ota.inactiveApp;
  const okGo = await message('¿Instalar este firmware?', `
    <p><strong>${esc(fwTitle(fw))}</strong> (${esc(fw.name)}) se escribirá en <strong>app${target}</strong>.</p>
    <p class="muted small">El firmware actual queda en app${state.ota.activeApp} como reserva. Ajustes, libros y bootloader no se tocan.</p>`,
  [{ label: 'Cancelar', value: false }, { label: 'Instalar', primary: true }]);
  if (!okGo) return;

  const steps = ['Leyendo tabla de particiones', 'Leyendo datos OTA', `Escribiendo firmware en app${target}`, 'Activando el nuevo slot', 'Reiniciando'];
  const res = await run('Instalando firmware', steps, async () => {
    const r = await state.session.installFirmware(fw.data, {
      onStep: (n) => progress.step(n),
      onProgress: (d, t) => progress.pct(d, t),
    });
    progress.step('Reiniciando');
    await disconnect(true);
    return r;
  });
  if (res) {
    log(`Instalado en app${res.slot}.`);
    message('¡Firmware instalado!', `
      <p>Para arrancarlo:</p>
      <ol><li>Desconecta y vuelve a conectar el cable USB.</li><li>Mantén pulsado el botón de encendido hasta que el lector arranque.</li></ol>
      <p class="muted small">Si el firmware no consigue arrancar, el bootloader vuelve solo al anterior. Si tu firmware no confirma el arranque (<code>esp_ota_mark_app_valid_cancel_rollback</code>), puede que haya que instalar dos veces.</p>`);
  }
});

// --- Backups & tools -------------------------------------------------------------------

$('#btn-backup-app').addEventListener('click', async () => {
  const idx = state.ota.activeApp;
  const sl = state.slots[idx];
  const data = await run('Respaldando el firmware activo', ['Calcular tamaño de la imagen', `Leer app${idx}`, 'Verificar'], async () => {
    progress.step('Calcular tamaño de la imagen');
    progress.step(`Leer app${idx}`);
    const d = await state.session.backupSlot(idx, (p, t) => progress.pct(p, t));
    progress.step('Verificar');
    return d;
  });
  if (data) {
    const name = `x4pro-${slug(slotLabel(sl).name)}-app${idx}-${today()}.bin`;
    download(data, name);
    log(`Respaldo guardado: ${name} (${fmtBytes(data.length)})`);
  }
});

$('#btn-backup-full').addEventListener('click', async () => {
  const go = await message('Volcado completo', '<p>Se leerán los 16 MB de flash. Tarda unos 25 minutos; deja la pestaña abierta y el cable conectado.</p>',
    [{ label: 'Cancelar', value: false }, { label: 'Empezar', primary: true }]);
  if (!go) return;
  const data = await run('Volcado completo de la flash', ['Leer 16 MB'], async () => {
    progress.step('Leer 16 MB');
    return state.session.backupFullFlash((p, t) => progress.pct(p, t));
  });
  if (data) {
    const name = `x4pro-flash-${slug(state.session?.info.mac)}-${today()}.bin`;
    download(data, name);
    log(`Volcado guardado: ${name}`);
  }
});

$('#btn-swap').addEventListener('click', async () => {
  const from = state.ota.activeApp;
  const to = state.ota.inactiveApp;
  const other = state.slots[to];
  const go = await message('¿Cambiar de slot?', `<p>El lector arrancará <strong>app${to}</strong> (${esc(slotLabel(other).name)}) en lugar de app${from}.</p>`,
    [{ label: 'Cancelar', value: false }, { label: 'Cambiar', primary: true }]);
  if (!go) return;
  const res = await run('Cambiando el slot de arranque', ['Leer datos OTA', 'Escribir otadata', 'Reiniciando'], async () => {
    progress.step('Leer datos OTA');
    progress.step('Escribir otadata');
    const r = await state.session.swapBootSlot();
    progress.step('Reiniciando');
    await disconnect(true);
    return r;
  });
  if (res) message('Slot cambiado', `<p>Ahora arranca app${res.slot}. Desconecta y vuelve a conectar el cable, y mantén pulsado el botón de encendido.</p>`);
});

$('#btn-restore-full').addEventListener('click', () => $('#restore-input').click());
$('#restore-input').addEventListener('change', async (e) => {
  const f = e.target.files[0];
  e.target.value = '';
  if (!f) return;
  const data = new Uint8Array(await f.arrayBuffer());
  const go = await message('Restaurar volcado completo', `
    <p>Vas a sobrescribir <strong>toda</strong> la flash con <code>${esc(f.name)}</code> (${fmtBytes(data.length)}). Esto reemplaza bootloader, particiones, ajustes y firmware.</p>
    <p>Escribe <strong>RESTAURAR</strong> para confirmar:</p>
    <input id="confirm-text" class="input" autocomplete="off">`,
  [{ label: 'Cancelar', value: false }, { label: 'Restaurar', danger: true, validate: () => $('#confirm-text').value.trim() === 'RESTAURAR' }]);
  if (!go) return;
  const ok = await run('Restaurando volcado completo', ['Escribir 16 MB', 'Reiniciando'], async () => {
    progress.step('Escribir 16 MB');
    await state.session.restoreFullFlash(data, (p, t) => progress.pct(p, t));
    progress.step('Reiniciando');
    await disconnect(true);
    return true;
  });
  if (ok) message('Volcado restaurado', '<p>Desconecta y vuelve a conectar el cable, y mantén pulsado el botón de encendido.</p>');
});

// --- Serial monitor ----------------------------------------------------------------

const monEl = $('#monitor');
async function startMonitor() {
  let port;
  try { port = await pickPort(); } catch (err) { if (err.name !== 'NotFoundError') errorBox(err); return; }
  try {
    await port.open({ baudRate: 115200, bufferSize: 65536 });
    // Keep EN/IO0 released so opening the port doesn't reset the reader.
    await port.setSignals({ dataTerminalReady: false, requestToSend: false });
  } catch (err) {
    errorBox(new Error(`No se pudo abrir el puerto: ${err.message}`));
    return;
  }
  const mon = { port, reader: null, active: true };
  state.monitor = mon;
  monEl.hidden = false;
  $('#btn-monitor').textContent = 'Cerrar monitor';
  $('#btn-connect').disabled = true;
  log('Monitor serie abierto (115200).');
  const decoder = new TextDecoder();
  (async () => {
    while (mon.active && port.readable) {
      mon.reader = port.readable.getReader();
      try {
        for (;;) {
          const { value, done } = await mon.reader.read();
          if (done) break;
          monEl.textContent += decoder.decode(value, { stream: true });
          if (monEl.textContent.length > 200000) monEl.textContent = monEl.textContent.slice(-150000);
          if ($('#opt-autoscroll').checked) monEl.scrollTop = monEl.scrollHeight;
        }
      } catch { break; } finally { mon.reader.releaseLock(); }
    }
    if (state.monitor === mon) await stopMonitor();
  })();
}

async function stopMonitor() {
  const mon = state.monitor;
  if (!mon) return;
  state.monitor = null;
  mon.active = false;
  try { await mon.reader?.cancel(); } catch { /* ignore */ }
  try { await mon.port.close(); } catch { /* ignore */ }
  $('#btn-monitor').textContent = 'Abrir monitor';
  log('Monitor serie cerrado.');
  refreshButtons();
}

$('#btn-monitor').addEventListener('click', () => (state.monitor ? stopMonitor() : startMonitor()));
$('#btn-monitor-clear').addEventListener('click', () => { monEl.textContent = ''; });

window.addEventListener('beforeunload', (e) => { if (state.busy) e.preventDefault(); });

renderConnection();
log('Listo. Conecta tu X4 Pro para empezar.');
