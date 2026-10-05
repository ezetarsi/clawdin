// Instalador por USB (Web Serial) con esptool-js.
//
// Lee el manifiesto de la versión (formato de ESP Web Tools: builds por
// chipFamily, cada uno con parts {path, offset} relativos al manifiesto),
// baja los binarios sin token, entra al modo descarga con la secuencia de
// reset de esptool, graba, verifica con MD5 y reinicia la placa.
//
// La secuencia está copiada de lo que hace ESP Web Tools 10.4.0 con
// esptool-js 0.6.x (src/flash.ts), que es lo probado en placas reales.
//
// esptool-js va copiado en studio/vendor (mismo origen, SHA-256 fijado en
// studio/test/static.test.mjs): la página tiene el token, así que no carga
// código de un CDN sin control. ESP Web Tools (plan B) sigue en unpkg, sólo
// cuando alguien lo pide y sólo de su carpeta con versión fija (ver la CSP).

import { md5Hex } from './md5.js';

export const ESPTOOL_VERSION = '0.6.1';
export const ESPTOOL_SHA256 = 'ef7d5a237d3f273ecf546bcee65dddad90bd82cf02f22a980d1537e0cd79a152';
export const ESPTOOL_URL = new URL(`../vendor/esptool-js-${ESPTOOL_VERSION}/bundle.js`, import.meta.url).href;
export const EWT_VERSION = '10.4.0';
export const EWT_URL = `https://unpkg.com/esp-web-tools@${EWT_VERSION}/dist/web/install-button.js?module`;

export const DEFAULT_BAUDRATE = 115200;

export class FlashError extends Error {
  constructor(code, message, { cause = null } = {}) {
    super(message);
    this.name = 'FlashError';
    this.code = code;
    this.cause = cause;
  }
}

/** Mensajes en castellano para cada falla; `boot` dice si conviene mostrar la ayuda de BOOT. */
export const FLASH_ERRORS = {
  manifest: { boot: false, text: 'No pude leer el manifiesto de esa versión en el servidor.' },
  download: { boot: false, text: 'No pude bajar el firmware del servidor.' },
  port_busy: {
    boot: false,
    text: 'No pude abrir el puerto: otro programa lo está usando (otro monitor serie, el IDE de Arduino, VS Code u otra pestaña). Cerralo y probá de nuevo.',
  },
  connect_failed: {
    boot: true,
    text: 'La placa no respondió. Seguramente no entró sola al modo descarga: hacelo a mano con el botón BOOT (abajo te explico cómo) y probá de nuevo.',
  },
  wrong_chip: { boot: false, text: 'La placa conectada no es un ESP32-S3: este firmware no es para ella.' },
  erase_failed: { boot: true, text: 'Falló el borrado de la memoria.' },
  write_failed: {
    boot: true,
    text: 'Falló la grabación. Probá con otro cable USB (que sea de datos) u otro puerto de la compu, y si sigue fallando, entrá al modo descarga con BOOT.',
  },
  verify_failed: { boot: false, text: 'Lo grabado no coincide con el archivo (MD5). Probá de nuevo; si se repite, cambiá el cable.' },
  device_lost: { boot: false, text: 'Se desconectó la placa en el medio. Revisá el cable y probá de nuevo.' },
};

export function flashErrorInfo(code) {
  return FLASH_ERRORS[code] ?? { boot: false, text: 'Algo falló durante la instalación.' };
}

let esptoolPromise = null;

/** Carga esptool-js (la copia de studio/vendor), una sola vez. */
export function loadEsptool(url = ESPTOOL_URL) {
  esptoolPromise ??= import(url).catch((err) => {
    esptoolPromise = null;
    throw new FlashError('download', 'No pude cargar el instalador (esptool-js) del servidor. Recargá la página y probá de nuevo.', { cause: err });
  });
  return esptoolPromise;
}

/** El build del manifiesto para este chip (igual que ESP Web Tools). */
export function pickBuild(manifest, chipFamily, serialType = null) {
  const builds = Array.isArray(manifest?.builds) ? manifest.builds : [];
  return (
    builds.find((b) => b.chipFamily === chipFamily && serialType && b.serialType === serialType) ||
    builds.find((b) => b.chipFamily === chipFamily && b.serialType === undefined) ||
    builds.find((b) => b.chipFamily === chipFamily) ||
    null
  );
}

export function validateManifest(manifest) {
  if (!manifest || typeof manifest !== 'object' || !Array.isArray(manifest.builds) || !manifest.builds.length) {
    return 'El manifiesto no tiene builds.';
  }
  for (const build of manifest.builds) {
    if (typeof build?.chipFamily !== 'string' || !Array.isArray(build.parts) || !build.parts.length) {
      return 'El manifiesto tiene un build sin chipFamily o sin parts.';
    }
    for (const part of build.parts) {
      if (typeof part?.path !== 'string' || !Number.isInteger(part.offset) || part.offset < 0) {
        return 'El manifiesto tiene una parte sin path u offset.';
      }
    }
  }
  return null;
}

export async function fetchManifest(manifestUrl, { fetchFn = globalThis.fetch, baseUrl = globalThis.location?.href } = {}) {
  const url = new URL(manifestUrl, baseUrl).toString();
  let res;
  try {
    res = await fetchFn(url, { cache: 'no-store', credentials: 'omit' });
  } catch (err) {
    throw new FlashError('manifest', FLASH_ERRORS.manifest.text, { cause: err });
  }
  if (!res.ok) throw new FlashError('manifest', `${FLASH_ERRORS.manifest.text} (${res.status})`);
  let manifest;
  try {
    manifest = await res.json();
  } catch (err) {
    throw new FlashError('manifest', 'El manifiesto no es un JSON válido.', { cause: err });
  }
  const problem = validateManifest(manifest);
  if (problem) throw new FlashError('manifest', problem);
  return { manifest, url };
}

/** Baja un archivo como Uint8Array informando el avance si el servidor manda el largo. */
export async function downloadBytes(url, { fetchFn = globalThis.fetch, onProgress = null } = {}) {
  let res;
  try {
    res = await fetchFn(url, { cache: 'no-store', credentials: 'omit' });
  } catch (err) {
    throw new FlashError('download', FLASH_ERRORS.download.text, { cause: err });
  }
  if (!res.ok) throw new FlashError('download', `${FLASH_ERRORS.download.text} (${res.status} en ${url.split('/').pop()})`);
  const total = Number(res.headers?.get?.('content-length')) || 0;
  if (!res.body?.getReader) {
    const data = new Uint8Array(await res.arrayBuffer());
    onProgress?.(data.length, data.length);
    return data;
  }
  const reader = res.body.getReader();
  const chunks = [];
  let received = 0;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    onProgress?.(received, total);
  }
  const data = new Uint8Array(received);
  let offset = 0;
  for (const chunk of chunks) {
    data.set(chunk, offset);
    offset += chunk.length;
  }
  return data;
}

function classifyConnectError(err) {
  const name = err?.name || err?.cause?.name;
  const message = String(err?.message || err || '');
  if (name === 'NetworkError' || name === 'InvalidStateError' || /failed to open serial port|already open/i.test(message)) {
    return 'port_busy';
  }
  if (/device has been lost|disconnected/i.test(message)) return 'device_lost';
  return 'connect_failed';
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Graba la placa. Pasos que informa onStep: manifest, download, connect,
 * erase, write, reset, done. onProgress({step, done, total}). onLog(texto).
 *
 * `port` es un SerialPort elegido por el usuario y cerrado. `images` permite
 * grabar archivos locales ([{name, data, address}]) en lugar de un manifiesto.
 */
export async function flashFirmware({
  port,
  manifestUrl = null,
  images = null,
  chipFamily = 'ESP32-S3',
  eraseFirst = false,
  baudrate = DEFAULT_BAUDRATE,
  fetchFn = globalThis.fetch,
  baseUrl = globalThis.location?.href,
  esptool = null,
  md5 = md5Hex,
  onStep = () => {},
  onProgress = () => {},
  onLog = () => {},
}) {
  const started = Date.now();
  const log = (text) => onLog(String(text));
  let build = null;
  let manifestAbs = null;
  let files = images ? images.map((img) => ({ name: img.name, data: img.data, address: img.address })) : null;

  const downloadParts = async (selected) => {
    onStep('download', { build: selected });
    const out = [];
    const totals = new Array(selected.parts.length).fill(0);
    const done = new Array(selected.parts.length).fill(0);
    for (let i = 0; i < selected.parts.length; i++) {
      const part = selected.parts[i];
      const url = new URL(part.path, manifestAbs).toString();
      log(`Bajando ${part.path}...`);
      const data = await downloadBytes(url, {
        fetchFn,
        onProgress: (received, total) => {
          done[i] = received;
          totals[i] = total || received;
          onProgress({ step: 'download', done: done.reduce((a, b) => a + b, 0), total: totals.reduce((a, b) => a + b, 0) });
        },
      });
      out.push({ name: part.path.split('/').pop(), data, address: part.offset });
    }
    return out;
  };

  // 1. Manifiesto y, si no hay dudas sobre el build, los binarios (antes de tocar la placa).
  let manifest = null;
  if (!files) {
    onStep('manifest', {});
    ({ manifest, url: manifestAbs } = await fetchManifest(manifestUrl, { fetchFn, baseUrl }));
    const families = new Set(manifest.builds.map((b) => b.chipFamily));
    if (families.size === 1) {
      build = pickBuild(manifest, [...families][0]);
      files = await downloadParts(build);
    }
  }

  const lib = esptool ?? (await loadEsptool());
  onStep('connect', {});
  const transport = new lib.Transport(port, false);
  const loader = new lib.ESPLoader({
    transport,
    baudrate,
    enableTracing: false,
    debugLogging: false,
    terminal: {
      clean() {},
      writeLine: (line) => log(line),
      write: (text) => log(text),
    },
  });

  let connected = false;
  const resetAndClose = async () => {
    if (connected) {
      try {
        await transport.setRTS(true);
        await sleep(100);
        await loader.after();
      } catch {
        // la placa ya no responde: igual se cierra el puerto
      }
    }
    try {
      await transport.disconnect();
    } catch {
      // ya estaba cerrado
    }
  };

  let chipName;
  try {
    const description = await loader.main();
    connected = true;
    chipName = loader.chip?.CHIP_NAME ?? String(description);
    log(`Placa: ${description}`);
  } catch (err) {
    await resetAndClose();
    const code = classifyConnectError(err);
    throw new FlashError(code, flashErrorInfo(code).text, { cause: err });
  }

  try {
    if (manifest) {
      const portInfo = port.getInfo?.() ?? {};
      const cdc = portInfo.usbVendorId === 0x303a && [0x1001, 0x1002, 0x1003, 0x0002, 0x0003].includes(portInfo.usbProductId);
      const match = pickBuild(manifest, chipName, cdc ? 'cdc' : 'uart');
      if (!match) throw new FlashError('wrong_chip', `La placa conectada es un ${chipName} y esta versión es para ${[...new Set(manifest.builds.map((b) => b.chipFamily))].join(', ')}.`);
      if (match !== build) {
        build = match;
        files = await downloadParts(build);
      }
    } else if (chipFamily && chipName !== chipFamily) {
      throw new FlashError('wrong_chip', `La placa conectada es un ${chipName}, no un ${chipFamily}.`);
    }

    if (eraseFirst) {
      onStep('erase', {});
      try {
        await loader.eraseFlash();
      } catch (err) {
        throw new FlashError('erase_failed', FLASH_ERRORS.erase_failed.text, { cause: err });
      }
    }

    onStep('write', {});
    const totalBytes = files.reduce((sum, f) => sum + f.data.length, 0);
    let written = 0;
    try {
      await loader.writeFlash({
        fileArray: files.map((f) => ({ data: f.data, address: f.address })),
        flashSize: 'keep',
        flashMode: 'keep',
        flashFreq: 'keep',
        eraseAll: false,
        compress: true,
        calculateMD5Hash: md5 ? (image) => md5(image) : undefined,
        reportProgress: (index, sent, total) => {
          const uncompressed = total > 0 ? (sent / total) * files[index].data.length : 0;
          if (sent === total) {
            written += uncompressed;
            onProgress({ step: 'write', done: written, total: totalBytes });
            return;
          }
          onProgress({ step: 'write', done: written + uncompressed, total: totalBytes });
        },
      });
    } catch (err) {
      const message = String(err?.message || err);
      if (/md5/i.test(message)) throw new FlashError('verify_failed', FLASH_ERRORS.verify_failed.text, { cause: err });
      if (/device has been lost|disconnected/i.test(message)) throw new FlashError('device_lost', FLASH_ERRORS.device_lost.text, { cause: err });
      throw new FlashError('write_failed', FLASH_ERRORS.write_failed.text, { cause: err });
    }

    onStep('reset', {});
    await resetAndClose();
    onStep('done', {});
    return { chip: chipName, bytes: totalBytes, ms: Date.now() - started, build };
  } catch (err) {
    await resetAndClose();
    throw err;
  }
}

/** La MAC que imprime esptool al conectar ("MAC: aa:bb:cc:dd:ee:ff"). */
export function macFromLog(line) {
  const m = /^MAC:\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})/i.exec(String(line).trim());
  return m ? m[1].toLowerCase() : null;
}
