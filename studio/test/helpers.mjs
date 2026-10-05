// Ayudas para los tests del Studio: fetch y XHR de mentira, puertos serie
// falsos, imágenes de ESP-IDF sintéticas y un armador de .zip.

import { crc32 as zlibCrc32, deflateRawSync } from 'node:zlib';

export const json = (body, status = 200, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...headers } });

/**
 * fetch de mentira. `routes` mapea "MÉTODO url" (o sólo la url) a una
 * función que devuelve un Response (o tira, para simular un corte de red).
 */
export function mockFetch(routes = {}) {
  const calls = [];
  const fn = async (url, init = {}) => {
    const method = init.method || 'GET';
    const call = { url: String(url), method, headers: { ...(init.headers || {}) }, body: init.body, init };
    calls.push(call);
    const handler = routes[`${method} ${url}`] ?? routes[String(url)];
    if (!handler) return json({ error: `sin ruta para ${method} ${url}` }, 404);
    return handler(call);
  };
  fn.calls = calls;
  return fn;
}

/** XMLHttpRequest de mentira: guarda lo que se mandó y contesta lo que digas. */
export function fakeXhrClass({ status = 201, body = {}, progress = [0.5, 1] } = {}) {
  const instances = [];
  class FakeXhr {
    constructor() {
      this.headers = {};
      this.upload = {};
      instances.push(this);
    }
    open(method, url) {
      this.method = method;
      this.url = url;
    }
    setRequestHeader(name, value) {
      this.headers[name] = value;
    }
    getResponseHeader(name) {
      return name.toLowerCase() === 'content-type' ? 'application/json' : null;
    }
    abort() {
      this.onabort?.();
    }
    send(payload) {
      this.payload = payload;
      setTimeout(() => {
        for (const p of progress) this.upload.onprogress?.({ lengthComputable: true, loaded: p * 1000, total: 1000 });
        this.status = status;
        this.responseText = JSON.stringify(body);
        this.onload?.();
      }, 0);
    }
  }
  FakeXhr.instances = instances;
  return FakeXhr;
}

export const tick = (ms = 5) => new Promise((resolve) => setTimeout(resolve, ms));

/** Un SerialPort falso que entrega `chunks` (texto) y deja agregar más. */
export function fakeSerialPort({ chunks = [], info = { usbVendorId: 0x303a, usbProductId: 0x1001 } } = {}) {
  const encoder = new TextEncoder();
  let controller;
  const port = {
    readable: null,
    opened: null,
    closed: false,
    signals: [],
    getInfo: () => info,
    async open(options) {
      if (this.opened && !this.closed) {
        const err = new Error('The port is already open.');
        err.name = 'InvalidStateError';
        throw err;
      }
      this.opened = options;
      this.closed = false;
      this.readable = new ReadableStream({
        start(c) {
          controller = c;
          for (const chunk of chunks) c.enqueue(encoder.encode(chunk));
        },
      });
    },
    async close() {
      this.closed = true;
      this.readable = null;
    },
    async setSignals(signals) {
      this.signals.push(signals);
    },
    push(text) {
      controller.enqueue(typeof text === 'string' ? encoder.encode(text) : text);
    },
    end() {
      controller.close();
    },
  };
  return port;
}

// ---------------------------------------------------------------- imágenes

function writeString(bytes, offset, text, length) {
  const data = new TextEncoder().encode(text);
  bytes.set(data.subarray(0, length - 1), offset);
}

/** La URL de OTA del servidor de los tests (la que traen compiladas las apps de mentira). */
export const OTA_URL = 'https://clawdin.example.com/xiaozhi/ota/';

/** El version.json de la CI, con la URL de OTA. */
export const versionJsonText = (fields = {}) => JSON.stringify({ ota_url: OTA_URL, ...fields });

/**
 * Una app de ESP-IDF mínima con su esp_app_desc_t y la URL de OTA como texto
 * terminado en cero (como CONFIG_OTA_URL en .rodata; `otaUrl: null` la saca).
 */
export function appImage({ version = '1.2.0', chip = 9, project = 'xiaozhi', size = 4096, fill = 0x11, otaUrl = OTA_URL } = {}) {
  const bytes = new Uint8Array(size).fill(fill);
  bytes.fill(0, 0, 32 + 256);
  bytes[0] = 0xe9;
  bytes[1] = 4;
  bytes[12] = chip & 0xff;
  bytes[13] = chip >> 8;
  const view = new DataView(bytes.buffer);
  view.setUint32(32, 0xabcd5432, true);
  writeString(bytes, 48, version, 32);
  writeString(bytes, 80, project, 32);
  writeString(bytes, 112, '21:40:00', 16);
  writeString(bytes, 128, 'Oct  4 2026', 16);
  writeString(bytes, 144, 'v6.1', 32);
  if (otaUrl != null) {
    const text = new TextEncoder().encode(otaUrl);
    bytes[320] = 0;
    bytes.set(text, 321);
    bytes[321 + text.length] = 0;
  }
  return bytes;
}

/** Imagen completa: bootloader en 0x0, tabla de particiones en 0x8000 y la app en `appOffset`. */
export function mergedImage({ app = appImage(), chip = 9, appOffset = 0x20000, partitionTable = true } = {}) {
  const bytes = new Uint8Array(appOffset + app.length).fill(0xff);
  bytes.fill(0, 0, 24);
  bytes[0] = 0xe9;
  bytes[1] = 3;
  bytes[12] = chip & 0xff;
  bytes[13] = chip >> 8;
  if (partitionTable) {
    bytes[0x8000] = 0xaa;
    bytes[0x8001] = 0x50;
  }
  bytes.set(app, appOffset);
  return bytes;
}

// ---------------------------------------------------------------- zip

/** Arma un .zip: entries = [{name, data (Uint8Array|string), method: 0|8}]. */
export function buildZip(entries) {
  const encoder = new TextEncoder();
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const entry of entries) {
    const data = typeof entry.data === 'string' ? encoder.encode(entry.data) : entry.data;
    const method = entry.method ?? 8;
    const body = method === 8 ? new Uint8Array(deflateRawSync(data)) : data;
    const name = encoder.encode(entry.name);
    const crc = zlibCrc32(data) >>> 0;
    const local = new Uint8Array(30 + name.length + body.length);
    const lv = new DataView(local.buffer);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(6, 0x0800, true);
    lv.setUint16(8, method, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, body.length, true);
    lv.setUint32(22, data.length, true);
    lv.setUint16(26, name.length, true);
    local.set(name, 30);
    local.set(body, 30 + name.length);
    const central = new Uint8Array(46 + name.length);
    const cv = new DataView(central.buffer);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true);
    cv.setUint16(10, method, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, body.length, true);
    cv.setUint32(24, data.length, true);
    cv.setUint16(28, name.length, true);
    cv.setUint32(42, offset, true);
    central.set(name, 46);
    locals.push(local);
    centrals.push(central);
    offset += local.length;
  }
  const cdSize = centrals.reduce((n, c) => n + c.length, 0);
  const eocd = new Uint8Array(22);
  const ev = new DataView(eocd.buffer);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, cdSize, true);
  ev.setUint32(16, offset, true);
  const out = new Uint8Array(offset + cdSize + 22);
  let p = 0;
  for (const part of [...locals, ...centrals, eocd]) {
    out.set(part, p);
    p += part.length;
  }
  return out;
}

// ---------------------------------------------------------------- esptool falso

export function fakeEsptool({ chipName = 'ESP32-S3', mainError = null, writeError = null } = {}) {
  const events = [];
  class Transport {
    constructor(port, tracing) {
      this.port = port;
      events.push(['transport', tracing]);
    }
    async setRTS(value) {
      events.push(['rts', value]);
    }
    async disconnect() {
      events.push(['disconnect']);
    }
  }
  class ESPLoader {
    constructor(options) {
      this.options = options;
      this.chip = { CHIP_NAME: chipName };
      events.push(['loader', options.baudrate]);
    }
    async main() {
      if (mainError) throw mainError;
      this.options.terminal.writeLine('Chip is ESP32-S3 (QFN56) (revision v0.2)');
      this.options.terminal.writeLine('MAC: AA:BB:CC:DD:EE:0F');
      events.push(['main']);
      return `${chipName} (QFN56) (revision v0.2)`;
    }
    async eraseFlash() {
      events.push(['erase']);
    }
    async writeFlash(options) {
      events.push(['write', options.fileArray.map((f) => [f.address, f.data.length]), typeof options.calculateMD5Hash, options.flashSize, options.compress]);
      if (writeError) throw writeError;
      options.fileArray.forEach((file, i) => {
        options.calculateMD5Hash?.(file.data);
        options.reportProgress(i, 0, 100);
        options.reportProgress(i, 40, 100);
        options.reportProgress(i, 100, 100);
      });
    }
    async after() {
      events.push(['after']);
    }
  }
  return { lib: { Transport, ESPLoader }, events };
}
