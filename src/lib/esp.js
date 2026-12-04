/**
 * Low-level ESP32 helpers for the X4 Flasher.
 *
 * The OTA-slot flashing model, the otadata handling, the image validator and
 * the small-packet readFlash are ported from crosspoint-tools
 * (https://github.com/crosspoint-reader/crosspoint-tools, MIT License,
 * Copyright (c) 2025 SoFriendly), which is proven on the Xteink X4 Pro.
 */

// --- Byte utilities ---------------------------------------------------------

export const u32le = (v) => new Uint8Array([v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff, (v >>> 24) & 0xff]);
export const readU32 = (b, o = 0) => ((b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0);
export const hex = (n, pad = 0) => '0x' + n.toString(16).padStart(pad, '0');
const eqBytes = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
export const toHexStr = (b) => Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');

function cstr(bytes) {
  const end = bytes.indexOf(0);
  return new TextDecoder().decode(end >= 0 ? bytes.subarray(0, end) : bytes).replace(/[^\x20-\x7e]/g, '').trim();
}

// --- CRC32 (IDF crc32_le) ---------------------------------------------------

const CRC_TABLE = new Uint32Array(256);
for (let i = 0; i < 256; i++) {
  let c = i;
  for (let j = 0; j < 8; j++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  CRC_TABLE[i] = c >>> 0;
}
function crc32(data, previous = 0) {
  let crc = previous === 0 ? 0 : (previous ^ 0xffffffff) >>> 0;
  for (let i = 0; i < data.length; i++) crc = CRC_TABLE[(crc ^ data[i]) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}
const otaCrc = (seq) => u32le(crc32(u32le(seq), 0xffffffff));

// --- MD5 (RFC 1321; WebCrypto has none, the stub uses it for reads) ----------

const MD5_K = new Uint32Array(64);
for (let i = 0; i < 64; i++) MD5_K[i] = Math.floor(Math.abs(Math.sin(i + 1)) * 2 ** 32);
const MD5_S = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21];

export function md5(input) {
  const bitLen = input.length * 8;
  const padded = (Math.floor((input.length + 8) / 64) + 1) * 64;
  const msg = new Uint8Array(padded);
  msg.set(input);
  msg[input.length] = 0x80;
  msg.set(u32le(bitLen >>> 0), padded - 8);
  msg.set(u32le(Math.floor(bitLen / 2 ** 32)), padded - 4);
  let a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
  const M = new Uint32Array(16);
  for (let chunk = 0; chunk < padded; chunk += 64) {
    for (let i = 0; i < 16; i++) M[i] = readU32(msg, chunk + i * 4);
    let A = a0, B = b0, C = c0, D = d0;
    for (let i = 0; i < 64; i++) {
      let F, g;
      if (i < 16) { F = (B & C) | (~B & D); g = i; }
      else if (i < 32) { F = (D & B) | (~D & C); g = (5 * i + 1) % 16; }
      else if (i < 48) { F = B ^ C ^ D; g = (3 * i + 5) % 16; }
      else { F = C ^ (B | ~D); g = (7 * i) % 16; }
      const s = MD5_S[(i >> 4) * 4 + (i % 4)];
      F = (F + A + MD5_K[i] + M[g]) >>> 0;
      A = D; D = C; C = B;
      B = (B + ((F << s) | (F >>> (32 - s)))) >>> 0;
    }
    a0 = (a0 + A) >>> 0; b0 = (b0 + B) >>> 0; c0 = (c0 + C) >>> 0; d0 = (d0 + D) >>> 0;
  }
  const out = new Uint8Array(16);
  out.set(u32le(a0), 0); out.set(u32le(b0), 4); out.set(u32le(c0), 8); out.set(u32le(d0), 12);
  return out;
}

// --- ESP application image --------------------------------------------------

const IMG_MAGIC = 0xe9;
const APP_DESC_MAGIC = 0xabcd5432;
export const CHIP_IDS = { 0x0000: 'ESP32', 0x0002: 'ESP32-S2', 0x0005: 'ESP32-C3', 0x0009: 'ESP32-S3', 0x000c: 'ESP32-C2', 0x000d: 'ESP32-C6', 0x0010: 'ESP32-H2', 0x0012: 'ESP32-P4', 0x0020: 'ESP32-S31' };

export function imageChipName(data) {
  if (data.length < 14) return null;
  return CHIP_IDS[data[12] | (data[13] << 8)] || null;
}

/** esp_app_desc_t sits at the start of the first segment (image offset 0x20). */
export function parseAppDesc(data) {
  if (data.length < 0x20 + 176 || data[0] !== IMG_MAGIC) return null;
  const d = data.subarray(0x20);
  if (readU32(d, 0) !== APP_DESC_MAGIC) return null;
  return {
    version: cstr(d.subarray(16, 48)),
    project: cstr(d.subarray(48, 80)),
    time: cstr(d.subarray(80, 96)),
    date: cstr(d.subarray(96, 112)),
    idf: cstr(d.subarray(112, 144)),
    sha: toHexStr(d.subarray(144, 152)),
  };
}

/**
 * Walks the image (header, segments, padding, checksum, optional SHA-256)
 * and throws on anything that is not a complete, intact app image.
 * Bounds are written as `total - pos < n` so a hostile length can't wrap.
 */
export async function validateImage(data) {
  const total = data.length;
  if (total < 24) throw new Error('El archivo es demasiado pequeño para ser un firmware.');
  if (data[0] !== IMG_MAGIC) throw new Error('No es un firmware ESP32 (falta el byte mágico 0xE9). ¿Seguro que es el .bin de la app?');
  const segCount = data[1];
  const hashAppended = (data[23] & 1) === 1;
  let xor = 0xef;
  let pos = 24;
  for (let i = 0; i < segCount; i++) {
    if (total - pos < 8) throw new Error('Firmware truncado: cabecera de segmento incompleta.');
    const len = readU32(data, pos + 4);
    pos += 8;
    if (len > total - pos) throw new Error('Firmware truncado: un segmento se sale del archivo.');
    for (let j = pos, end = pos + len; j < end; j++) xor ^= data[j];
    pos += len;
  }
  const padEnd = (pos + 16) & ~15;
  const expected = padEnd + (hashAppended ? 32 : 0);
  if (expected !== total) throw new Error(`Tamaño incoherente: la imagen declara ${expected} bytes y el archivo tiene ${total}.`);
  if ((xor & 0xff) !== data[padEnd - 1]) throw new Error('Checksum de segmentos incorrecto: archivo corrupto.');
  if (hashAppended) {
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', data.subarray(0, total - 32)));
    if (!eqBytes(digest, data.subarray(total - 32))) throw new Error('SHA-256 incorrecto: archivo corrupto o incompleto.');
  }
}

/** Rejects bootloaders and other non-app images, which carry no esp_app_desc_t. */
export function assertAppImage(data) {
  if (!parseAppDesc(data)) {
    throw new Error('Esto no es la app del firmware (parece un bootloader u otra imagen). Usa el firmware.bin principal de la compilación.');
  }
}

// --- Partition table --------------------------------------------------------

const PART_TYPES = {
  0x00: { 0x00: 'app-factory', 0x10: 'app-ota_0', 0x11: 'app-ota_1' },
  0x01: { 0x00: 'data-ota', 0x01: 'data-phy', 0x02: 'data-nvs', 0x03: 'data-coredump', 0x81: 'data-fat', 0x82: 'data-spiffs', 0x83: 'data-littlefs' },
};

export function parsePartitionTable(data) {
  const parts = [];
  for (let o = 0; o + 32 <= data.length; o += 32) {
    const e = data.subarray(o, o + 32);
    if (e.every((b) => b === 0xff)) break;
    if (e[0] === 0xeb && e[1] === 0xeb) continue; // MD5 row
    if (e[0] !== 0xaa || e[1] !== 0x50) break;
    parts.push({
      type: PART_TYPES[e[2]]?.[e[3]] || `type ${hex(e[2])}/${hex(e[3])}`,
      offset: readU32(e, 4),
      size: readU32(e, 8),
      label: cstr(e.subarray(12, 28)),
    });
  }
  return parts;
}

export const X4_PRO_FACTORY_TABLE = [
  { type: 'data-nvs', offset: 0x9000, size: 0x5000 },
  { type: 'data-ota', offset: 0xe000, size: 0x2000 },
  { type: 'app-ota_0', offset: 0x10000, size: 0x7e0000 },
  { type: 'app-ota_1', offset: 0x7f0000, size: 0x7e0000 },
  { type: 'data-spiffs', offset: 0xfd0000, size: 0x14000 },
  { type: 'data-coredump', offset: 0xfe4000, size: 0x1c000 },
];

export function matchesTable(actual, expected) {
  return actual.length === expected.length &&
    expected.every((e, i) => actual[i].type === e.type && actual[i].offset === e.offset && actual[i].size === e.size);
}

const FLASH_END = 0x1000000;
function assertSafe(p) {
  const end = (p.offset + p.size) >>> 0;
  if (p.offset < 0x9000 || end < p.offset || end > FLASH_END) {
    throw new Error(`La partición ${p.type} (${hex(p.offset)}..${hex(end)}) está fuera de la zona segura de la flash.`);
  }
}

export function extractLayout(parts) {
  const otadata = parts.find((p) => p.type === 'data-ota');
  const app0 = parts.find((p) => p.type === 'app-ota_0');
  const app1 = parts.find((p) => p.type === 'app-ota_1');
  if (!otadata) throw new Error('La tabla de particiones no tiene otadata.');
  if (!app0 || !app1) throw new Error('La tabla de particiones no tiene los dos slots OTA (app0/app1).');
  if (otadata.size < OTADATA_BYTES) throw new Error('La partición otadata es demasiado pequeña.');
  [otadata, app0, app1].forEach(assertSafe);
  return { otadataOffset: otadata.offset, slots: [app0, app1] };
}

// --- otadata ----------------------------------------------------------------

const OTA_SECTOR = 0x1000;
export const OTADATA_BYTES = 2 * OTA_SECTOR;
const OTA = { NEW: 0, PENDING_VERIFY: 1, VALID: 2, INVALID: 3, ABORTED: 4, UNDEFINED: 0xffffffff };
const OTA_BAD = new Set([OTA.INVALID, OTA.ABORTED]);

export function otaStateName(s) {
  return { 0: 'nuevo', 1: 'pendiente de verificar', 2: 'válido', 3: 'inválido', 4: 'abortado', 0xffffffff: 'sin definir' }[s] ?? `desconocido (${s})`;
}

function parseOtaSlot(data, o) {
  const sequence = readU32(data, o);
  return { sequence, state: readU32(data, o + 0x18), crcValid: eqBytes(data.subarray(o + 0x1c, o + 0x20), otaCrc(sequence)) };
}

/**
 * IDF: active app = (seq - 1) % 2 of the highest valid entry. The new entry
 * always goes in the OTHER otadata sector so a power cut leaves the old one.
 */
export function parseOtadata(data) {
  const s0 = parseOtaSlot(data, 0);
  const s1 = parseOtaSlot(data, OTA_SECTOR);
  const eligible = [[0, s0], [1, s1]]
    .filter(([, s]) => s.sequence !== 0xffffffff && s.crcValid && !OTA_BAD.has(s.state))
    .sort((a, b) => b[1].sequence - a[1].sequence);
  const activeSector = eligible.length ? eligible[0][0] : -1;
  const activeSeq = eligible.length ? eligible[0][1].sequence : 0;
  const activeState = eligible.length ? eligible[0][1].state : OTA.UNDEFINED;
  const activeApp = eligible.length ? (activeSeq - 1) % 2 : 0;
  const inactiveApp = 1 - activeApp;
  let newSeq = activeSeq + 1;
  while ((newSeq - 1) % 2 !== inactiveApp) newSeq++;
  return { s0, s1, activeApp, inactiveApp, activeSeq, activeState, newSeq, targetSector: activeSector < 0 ? 0 : 1 - activeSector };
}

/**
 * New entry is written as NEW (not VALID): on the X4 Pro's rollback-enabled
 * bootloader a NEW slot boots once as "pending verify" and rolls back to the
 * previous slot if the image can't boot, instead of bricking the reader.
 */
function buildOtaSector(existing, seq) {
  const s = new Uint8Array(existing);
  s.set(u32le(seq), 0);
  s.set(u32le(OTA.NEW), 0x18);
  s.set(otaCrc(seq), 0x1c);
  return s;
}

// --- Flasher session --------------------------------------------------------

const READ_BLOCK = 256;
// Packets the stub may send before waiting for our ACK. With 1, every 256
// bytes costs a full USB round trip (~10 KB/s). Keeping several small packets
// in flight hides that latency while each packet stays small enough not to be
// cut short (the 4 KB-packet drops seen on USB-Serial-JTAG in Chrome). If a
// fast read ever fails, the session falls back to 1 for good.
const READ_IN_FLIGHT_FAST = 16;
const READ_TIMEOUT_MS = 3000;
export const ESPRESSIF_VID = 0x303a;

let esptool = null;
async function loadEsptool() {
  if (!esptool) esptool = await import('esptool-js');
  return esptool;
}

export class X4Session {
  constructor(port, { log = () => {} } = {}) {
    this.port = port;
    this.log = log;
    this.loader = null;
    this.layout = null;
    this.info = null;
    this.readInFlight = READ_IN_FLIGHT_FAST;
  }

  get connected() { return !!this.loader; }

  async connect() {
    const { ESPLoader, Transport } = await loadEsptool();
    const transport = new Transport(this.port, false);
    const terminal = {
      clean() {},
      writeLine: (s) => this.log(s),
      write: (s) => { if (s.trim()) this.log(s); },
    };
    // A 64 KB receive buffer holds a whole stub packet; the 255-byte default
    // silently drops data on macOS USB-Serial-JTAG.
    this.loader = new ESPLoader({ transport, baudrate: 921600, romBaudrate: 115200, terminal, serialOptions: { bufferSize: 65536 } });
    await this.loader.main();
    await this.disableS3UsbWatchdogs();
    const chip = this.loader.chip;
    const [description, features, crystal, mac, flashSize] = await Promise.all([
      chip.getChipDescription(this.loader).catch(() => chip.CHIP_NAME),
      chip.getChipFeatures(this.loader).catch(() => []),
      chip.getCrystalFreq(this.loader).catch(() => null),
      chip.readMac(this.loader).catch(() => '?'),
      Promise.resolve(null),
    ]);
    let flash = flashSize;
    try { flash = await this.loader.detectFlashSize(); } catch { /* optional */ }
    let flashId = null;
    try { flashId = await this.loader.readFlashId(); } catch { /* optional */ }
    this.info = { chip: chip.CHIP_NAME, description, features, crystal, mac, flashSize: flash, flashId };
    return this.info;
  }

  // esptool.py's ESP32S3ROM.disable_watchdogs(): over USB-Serial-JTAG nothing
  // feeds the RTC/super WDT in download mode, so the chip could reset mid-flash.
  async disableS3UsbWatchdogs() {
    const lo = this.loader;
    if (lo.chip?.CHIP_NAME !== 'ESP32-S3') return;
    if (((await lo.readReg(0x3fcef14c)) & 0xff) !== 4) return; // not USB-JTAG
    const RTC = 0x60008000;
    await lo.writeReg(RTC + 0xb0, 0x50d83aa1);
    await lo.writeReg(RTC + 0x98, 0);
    await lo.writeReg(RTC + 0xb0, 0);
    await lo.writeReg(RTC + 0xb8, 0x8f1d312a);
    await lo.writeReg(RTC + 0xb4, ((await lo.readReg(RTC + 0xb4)) | 0x80000000) >>> 0);
    await lo.writeReg(RTC + 0xb8, 0);
  }

  /** Small-packet flash read (256 B packets, several in flight), MD5-checked by the stub. */
  async readFlash(addr, size, onProgress) {
    const lo = this.loader;
    const words = (...v) => v.reduce((pkt, x) => lo._appendArray(pkt, lo._intToByteArray(x)), new Uint8Array(0));
    await lo.checkCommand('read flash', lo.ESP_READ_FLASH, words(addr, size, READ_BLOCK, this.readInFlight));
    const data = new Uint8Array(size);
    let got = 0;
    while (got < size) {
      const pkt = await lo.transport.read(READ_TIMEOUT_MS);
      if (!pkt.length) continue;
      if (got + pkt.length > size) throw new Error(`La lectura en ${hex(addr)} devolvió más datos de los pedidos.`);
      data.set(pkt, got);
      got += pkt.length;
      await lo.transport.write(lo._intToByteArray(got));
      onProgress?.(got, size);
    }
    const digest = await lo.transport.read(READ_TIMEOUT_MS);
    if (toHexStr(digest) !== toHexStr(md5(data))) throw new Error(`MD5 incorrecto al leer ${hex(addr)}.`);
    return data;
  }

  async readFlashRetry(addr, size, onProgress, attempts = 3) {
    for (let i = 1; ; i++) {
      try {
        return await this.readFlash(addr, size, onProgress);
      } catch (err) {
        if (i >= attempts) throw err;
        if (this.readInFlight > 1) {
          this.readInFlight = 1;
          this.log(`La lectura rápida falló en ${hex(addr)} (${err.message}); sigo en modo seguro (más lento).`);
        } else {
          this.log(`Reintentando lectura en ${hex(addr)} (${err.message})`);
        }
        await new Promise((r) => setTimeout(r, 500));
        try { await this.loader.transport.flushInput(); } catch { /* ignore */ }
      }
    }
  }

  async writeFlash(address, data, onProgress) {
    await this.loader.writeFlash({
      fileArray: [{ data, address }],
      flashSize: 'keep', flashMode: 'keep', flashFreq: 'keep',
      eraseAll: false, compress: true,
      reportProgress: (_, written, total) => onProgress?.(written, total),
    });
  }

  async readPartitions() {
    const raw = await this.readFlashRetry(0x8000, 0x1000);
    const partitions = parsePartitionTable(raw);
    this.layout = extractLayout(partitions);
    return { partitions, factoryLayout: matchesTable(partitions, X4_PRO_FACTORY_TABLE) };
  }

  async readOtadata() {
    if (!this.layout) await this.readPartitions();
    const raw = await this.readFlashRetry(this.layout.otadataOffset, OTADATA_BYTES);
    return { raw, ota: parseOtadata(raw) };
  }

  /** Reads just enough of a slot to identify the firmware in it. */
  async identifySlot(index) {
    const slot = this.layout.slots[index];
    const head = await this.readFlashRetry(slot.offset, 0x200);
    if (head[0] !== IMG_MAGIC) return { empty: head.every((b) => b === 0xff), desc: null, chip: null };
    const info = { empty: false, desc: parseAppDesc(head), chip: imageChipName(head), length: null, md5: null };
    try {
      // The chip hashes its own flash in about a second, so a slot can be
      // matched against known builds without reading megabytes over USB.
      info.length = await this.slotImageLength(index);
      info.md5 = await this.loader.flashMd5sum(slot.offset, info.length);
    } catch (err) {
      this.log(`No se pudo calcular el MD5 de app${index}: ${err.message}`);
    }
    return info;
  }

  /** Length of the app image stored in a slot, by walking segment headers. */
  async slotImageLength(index) {
    const slot = this.layout.slots[index];
    const head = await this.readFlashRetry(slot.offset, 24);
    if (head[0] !== IMG_MAGIC) throw new Error(`El slot app${index} no contiene un firmware.`);
    let pos = 24;
    for (let i = 0; i < head[1]; i++) {
      const seg = await this.readFlashRetry(slot.offset + pos, 8);
      const len = readU32(seg, 4);
      pos += 8;
      if (len > slot.size - pos) throw new Error('Segmento fuera del slot: la imagen está dañada.');
      pos += len;
    }
    const len = ((pos + 16) & ~15) + ((head[23] & 1) ? 32 : 0);
    if (len > slot.size) throw new Error('La imagen es mayor que el slot.');
    return len;
  }

  /** Backs up the firmware image in a slot as an installable .bin. */
  async backupSlot(index, onProgress) {
    const len = await this.slotImageLength(index);
    const slot = this.layout.slots[index];
    const out = new Uint8Array(len);
    const CHUNK = 0x40000;
    for (let o = 0; o < len; o += CHUNK) {
      const n = Math.min(CHUNK, len - o);
      out.set(await this.readFlashRetry(slot.offset + o, n, (p) => onProgress?.(o + p, len)), o);
    }
    await validateImage(out);
    return out;
  }

  async backupFullFlash(onProgress) {
    const SIZE = FLASH_END;
    const CHUNK = 0x100000;
    const out = new Uint8Array(SIZE);
    for (let o = 0; o < SIZE; o += CHUNK) {
      out.set(await this.readFlashRetry(o, CHUNK, (p) => onProgress?.(o + p, SIZE)), o);
    }
    return out;
  }

  /**
   * OTA-style install: firmware goes into the slot that is NOT running, then
   * otadata is switched to it (state NEW, so the bootloader can roll back).
   * Bootloader, partition table and NVS (settings) are never touched.
   */
  async installFirmware(fw, { onStep, onProgress } = {}) {
    await validateImage(fw);
    assertAppImage(fw);
    const fwChip = imageChipName(fw);
    if (fwChip && this.info?.chip && fwChip !== this.info.chip) {
      throw new Error(`Este firmware es para ${fwChip} y el dispositivo es ${this.info.chip}. No se ha escrito nada.`);
    }
    onStep?.('Leyendo tabla de particiones');
    await this.readPartitions();
    onStep?.('Leyendo datos OTA');
    const { raw, ota } = await this.readOtadata();
    const dest = this.layout.slots[ota.inactiveApp];
    if (fw.length > dest.size) throw new Error(`El firmware (${fw.length} bytes) no cabe en app${ota.inactiveApp} (${dest.size} bytes).`);
    onStep?.(`Escribiendo firmware en app${ota.inactiveApp}`);
    await this.writeFlash(dest.offset, fw, onProgress);
    onStep?.('Activando el nuevo slot');
    await this.switchOtadata(raw, ota);
    return { slot: ota.inactiveApp };
  }

  /** Points the bootloader at the other slot (go back to the previous firmware). */
  async swapBootSlot() {
    const { raw, ota } = await this.readOtadata();
    const other = await this.identifySlot(ota.inactiveApp);
    if (other.empty || !other.desc && !other.chip) throw new Error(`El slot app${ota.inactiveApp} no contiene un firmware válido; no se cambia.`);
    await this.switchOtadata(raw, ota);
    return { slot: ota.inactiveApp };
  }

  async switchOtadata(raw, ota) {
    const start = ota.targetSector * OTA_SECTOR;
    const sector = buildOtaSector(raw.subarray(start, start + OTA_SECTOR), ota.newSeq);
    await this.writeFlash(this.layout.otadataOffset + start, sector);
    const check = parseOtadata(await this.readFlashRetry(this.layout.otadataOffset, OTADATA_BYTES));
    if (check.activeApp !== ota.inactiveApp || check.activeSeq !== ota.newSeq) {
      throw new Error(`La verificación de otadata falló: se esperaba app${ota.inactiveApp} (seq ${ota.newSeq}) y hay app${check.activeApp} (seq ${check.activeSeq}).`);
    }
  }

  /** Writes a full 16 MB dump back. Overwrites everything, bootloader included. */
  async restoreFullFlash(data, onProgress) {
    if (data.length !== FLASH_END) throw new Error(`Un volcado completo debe medir exactamente 16 MB; este mide ${data.length} bytes.`);
    if (data[0] !== IMG_MAGIC) throw new Error('El volcado no empieza con un bootloader ESP válido.');
    if (!parsePartitionTable(data.subarray(0x8000, 0x9000)).length) throw new Error('El volcado no contiene una tabla de particiones en 0x8000.');
    await this.writeFlash(0, data, onProgress);
  }

  async disconnect({ reset = true } = {}) {
    if (!this.loader) return;
    const lo = this.loader;
    try {
      await lo.transport.setDTR(false);
      if (reset) {
        await lo.transport.setRTS(true);
        await new Promise((r) => setTimeout(r, 100));
        await lo.after('hard_reset');
      } else {
        await lo.after('no_reset_stub');
      }
      await lo.transport.setDTR(false);
      await lo.transport.setRTS(false);
      await new Promise((r) => setTimeout(r, 100));
    } catch { /* the device may already be gone */ }
    try { await lo.transport.disconnect(); } catch { /* ignore */ }
    this.loader = null;
    this.layout = null;
  }
}
