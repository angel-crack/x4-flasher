export const EXPECTED_CHIP = 'ESP32-S3';

export const fmtBytes = (n) =>
  n >= 1048576 ? `${(n / 1048576).toFixed(2)} MB` : n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;
export const today = () => new Date().toISOString().slice(0, 10);
export const slug = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9.]+/g, '-').replace(/^-|-$/g, '') || 'fw';

export const KNOWN_PROJECTS = {
  xteink_app: 'Firmware de fábrica Xteink',
  'arduino-lib-builder': 'Firmware Arduino (CrossInk, CrossPoint…)',
};

/** Best label for a slot or image: a catalog build or the chosen file (by MD5), else its app description. */
export function describeImage({ desc, empty, md5 }, catalog = [], chosen = null) {
  if (md5) {
    const b = catalog.find((x) => x.md5 === md5);
    if (b) return { name: b.name, version: b.version || '', note: b.notes || b.date || '', match: 'catálogo' };
    if (chosen?.md5 === md5) return { name: chosen.title, version: '', note: chosen.name, match: 'archivo elegido' };
  }
  if (!desc) return { name: empty ? 'Vacío' : 'Firmware sin descripción', version: '', note: '' };
  const arduino = desc.project === 'arduino-lib-builder';
  return {
    name: KNOWN_PROJECTS[desc.project] || desc.project || 'Firmware',
    version: arduino ? '' : desc.version,
    note: arduino ? `Núcleo Arduino ${desc.version} · ${desc.idf}` : `Compilado ${desc.date} ${desc.time} · ${desc.idf}`,
  };
}

export function download(data, filename) {
  const url = URL.createObjectURL(new Blob([data], { type: 'application/octet-stream' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/** 95 → "1 h 35 min" */
export const time = (min) => (min < 60 ? `${min} min` : `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} min` : ''}`);
export const day = (d) => new Date(d).toLocaleDateString('es', { day: 'numeric', month: 'short' });

/** A field of an app's catalog, as a person reads it. */
export function sayValue(v, type) {
  if (v === null || v === undefined || v === '') return '—';
  if (type === 'boolean') return v ? 'sí' : 'no';
  if (typeof v === 'number') {
    if (type === 'minutes') return time(Math.round(v));
    const n = v.toLocaleString('es-CO', { maximumFractionDigits: type === 'money' ? 0 : 2 });
    return type === 'money' ? n.replace(/^(-?)/, '$1$') : type === 'percent' ? `${n} %` : n;
  }
  if (type === 'month') return new Date(`${v}T12:00`).toLocaleString('es', { month: 'short', year: 'numeric' });
  if (type === 'date') return day(`${v}T12:00`);
  if (type === 'datetime') return new Date(v).toLocaleString('es', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  return String(v);
}
