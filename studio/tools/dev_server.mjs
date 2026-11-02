// Servidor de desarrollo del Studio: sirve studio/ y una API de mentira en
// memoria que cumple el contrato (/api/...), para probar la interfaz sin el
// servidor de verdad. NO es el servidor de producción ni se publica.
//
//   node studio/tools/dev_server.mjs            # http://127.0.0.1:5180
//   PORT=5199 DELAY_MS=400 node studio/tools/dev_server.mjs
//
// El token se genera al arrancar y se muestra en la consola (o se toma de
// CLAWDIN_STUDIO_DEV_TOKEN). Sólo escucha en 127.0.0.1.
//
// Las versiones de ejemplo apuntan a binarios que no existen a propósito:
// si alguien prueba "Conectar e instalar" con ellas, falla al bajar el
// firmware, antes de tocar la placa. Las versiones que subas sí se sirven.
//
// Hablar: /api/voice/ticket y /api/voice/ws son de mentira (tools/dev_voice.mjs):
// contestan con textos (stt, llm, tts) y sin audio.
//
// /api/device es de mentira también: un Clawdin en línea (DEV_DEVICE_ONLINE=0
// para uno que se conectó hace 20 minutos). En línea, lo pedido se "aplica" a
// los 2 s, como si la placa lo hubiera tomado por el long-poll; apagado, queda
// pendiente para siempre.

import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';
import { createServer } from 'node:http';
import { readFile, stat } from 'node:fs/promises';
import { extname, join, normalize, sep } from 'node:path';
import { Readable } from 'node:stream';
import { fileURLToPath } from 'node:url';

import { createDevVoice } from './dev_voice.mjs';

const STUDIO = fileURLToPath(new URL('..', import.meta.url));
const SAMPLES = join(STUDIO, '..', 'design', 'voz', 'muestras_preset');
const PORT = Number(process.env.PORT) || 5180;
const DELAY_MS = Number(process.env.DELAY_MS) || 0;
const TOKEN = process.env.CLAWDIN_STUDIO_DEV_TOKEN || randomBytes(18).toString('base64url');
// La URL de OTA que la página controla antes de subir (la API de verdad la saca de CLAWDIN_DOMAIN).
const OTA_URL = process.env.CLAWDIN_STUDIO_DEV_OTA_URL || 'https://clawdin.example.com/xiaozhi/ota/';
const VERSION_RE = /^(0|[1-9]\d{0,4})(\.(0|[1-9]\d{0,4})){1,3}$/;

// esptool-js sale de studio/vendor (mismo origen); de unpkg, sólo la carpeta de ESP Web Tools 10.4.0.
export const CSP_APP = [
  "default-src 'self'",
  "script-src 'self' https://unpkg.com/esp-web-tools@10.4.0/dist/web/",
  "style-src 'self'",
  "img-src 'self' data:",
  "media-src 'self'",
  "connect-src 'self'",
  "frame-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join('; ');

// El micrófono, sólo para la propia página (Hablar). La misma que la API (PERMISSIONS_POLICY de app.py).
export const PERMISSIONS_POLICY = 'microphone=(self), camera=(), geolocation=(), payment=(), display-capture=()';

// La cara (mockup) usa estilos en atributos y se muestra dentro del Studio.
export const CSP_FACE = CSP_APP.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'").replace("frame-ancestors 'none'", "frame-ancestors 'self'");

const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.json': 'application/json; charset=utf-8',
  '.mp3': 'audio/mpeg',
  '.bin': 'application/octet-stream',
  '.png': 'image/png',
  '.txt': 'text/plain; charset=utf-8',
};

const VOICES = [
  ['wall_e_3', 'Wall-E 3', 'La primera elegida: robotito metálico con la voz de Tomás.', '0_wall_e_3.mp3'],
  ['cangrejito_tomas', 'Cangrejito (Tomás)', 'Un poco más agudo y rápido.', 'A_cangrejito_tomas.mp3'],
  ['bebe_robot_tomas', 'Bebé robot (Tomás)', 'Agudito, lento y con vibrato.', 'B_bebe_robot_tomas.mp3'],
  ['cangrejito_mateo_uy', 'Cangrejito (Mateo, Uruguay)', 'Como Cangrejito, con acento uruguayo.', 'C_cangrejito_mateo_uy.mp3'],
  ['tierna_valentina_uy', 'Tierna (Valentina, Uruguay)', 'Voz femenina suave, poco metal.', 'D_tierna_valentina_uy.mp3'],
  ['burbujita_elena', 'Burbujita (Elena)', 'Femenina, con burbujas de chorus.', 'E_burbujita_elena.mp3'],
  ['timido_tomas', 'Tímido (Tomás)', 'La elegida: lento y bajito.', 'F_timido_tomas.mp3'],
  ['chiquitin_tomas', 'Chiquitín (Tomás)', 'Agudito y suave.', 'G_chiquitin_tomas.mp3'],
  ['pompita_elena', 'Pompita (Elena)', 'Dulce, casi sin metal.', 'H_pompita_elena.mp3'],
  ['juguete_valentina_uy', 'Juguete a cuerda (Valentina, Uruguay)', 'Como un juguete a cuerda.', 'I_juguete_valentina_uy.mp3'],
].map(([id, label, description, file]) => ({ id, label, description, sample_url: `/files/voices/${file}` }));

const store = {
  settings: { voice_preset: 'timido_tomas', personality: { tone: 'normal', talk: 'normal' }, device_name: 'Clawdin' },
  device: {
    online: process.env.DEV_DEVICE_ONLINE !== '0',
    last_poll: null,
    last_seen: new Date(Date.now() - 20 * 60_000).toISOString(),
    device_id: 'aa:bb:cc:dd:ee:ff',
    firmware_version: '0.1.0',
    battery: { level: 82, charging: false },
    timezone_offset: -3,
    settings: { volume: 60, brightness: 70, drama_mode: false, night: { enabled: true, start: 23, end: 8 } },
    reported: { volume: 60, brightness: 70, drama_mode: false, night: { enabled: true, start: 23, end: 8 } },
    pending: [],
    errors: {},
    missing_tools: [],
    wifi: { current: 'Casa', signal: 'strong', saved: ['Casa', 'Oficina'], pending: [] },
    limits: { ssid_bytes: 32, password_min: 8, password_max: 64 },
  },
  versions: [
    {
      version: '0.1.0',
      date: '2026-09-28T18:12:00Z',
      changelog: '- Primera versión de prueba.\n- La cara con los 40 gestos.',
      size: 2_621_440,
      sha256: 'b1946ac92492d2347c6235b4d2611184b1946ac92492d2347c6235b4d2611184',
      manifest_url: '/files/firmware/0.1.0/manifest.json',
      ota_url: '/files/firmware/0.1.0/xiaozhi.bin',
      is_ota_target: false,
    },
    {
      version: '0.2.0',
      date: '2026-10-03T21:40:00Z',
      changelog: '## Versión de ejemplo del servidor de desarrollo\n- No la instales: sus binarios no existen.\n- Arregla el <b>brillo</b> de noche.',
      size: 2_686_976,
      sha256: '5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03',
      manifest_url: '/files/firmware/0.2.0/manifest.json',
      ota_url: '/files/firmware/0.2.0/xiaozhi.bin',
      is_ota_target: true,
    },
  ],
  files: new Map(),
};

for (const v of store.versions) {
  store.files.set(`firmware/${v.version}/manifest.json`, {
    type: TYPES['.json'],
    data: Buffer.from(JSON.stringify(manifestFor(v.version, 'no-existe.bin'), null, 2)),
  });
}

function manifestFor(version, mergedName = 'merged-binary.bin') {
  return {
    name: 'Clawdin',
    version,
    new_install_prompt_erase: true,
    builds: [{ chipFamily: 'ESP32-S3', parts: [{ path: mergedName, offset: 0 }] }],
  };
}

function securityHeaders(res, face = false) {
  res.setHeader('Content-Security-Policy', face ? CSP_FACE : CSP_APP);
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('Cross-Origin-Opener-Policy', 'same-origin');
  res.setHeader('Permissions-Policy', PERMISSIONS_POLICY);
}

function sendJson(res, status, body) {
  res.writeHead(status, { 'Content-Type': TYPES['.json'], 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(body));
}

function authorized(req) {
  const header = String(req.headers.authorization || '');
  const match = /^Bearer (.+)$/.exec(header);
  if (!match) return false;
  const a = Buffer.from(match[1]);
  const b = Buffer.from(TOKEN);
  return a.length === b.length && timingSafeEqual(a, b);
}

async function readJson(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  return JSON.parse(Buffer.concat(chunks).toString('utf8') || 'null');
}

async function readForm(req) {
  const headers = new Headers();
  for (const [k, v] of Object.entries(req.headers)) if (typeof v === 'string') headers.set(k, v);
  const request = new Request(`http://127.0.0.1${req.url}`, { method: req.method, headers, body: Readable.toWeb(req), duplex: 'half' });
  return request.formData();
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const voice = createDevVoice({ authorized, log: (line) => console.log(line) });

let nextRev = 1;
let applyTimer = null;

// La placa en línea toma lo pendiente en un par de segundos.
function applySoon() {
  const device = store.device;
  if (!device.online) return;
  clearTimeout(applyTimer);
  applyTimer = setTimeout(() => {
    for (const key of device.pending) if (key in device.reported) device.reported[key] = device.settings[key];
    for (const op of device.wifi.pending) {
      const saved = device.wifi.saved.filter((ssid) => ssid !== op.ssid);
      device.wifi.saved = op.op === 'add' ? [...saved, op.ssid] : saved;
    }
    device.pending = [];
    device.wifi.pending = [];
    device.last_seen = new Date().toISOString();
  }, 2000);
}

async function deviceApi(req, res, path) {
  const device = store.device;
  const body = req.method === 'GET' ? null : await readJson(req).catch(() => undefined);
  if (body === undefined) return sendJson(res, 400, { error: 'El cuerpo no es un JSON válido.' });
  const pend = (key) => {
    if (!device.pending.includes(key)) device.pending.push(key);
    applySoon();
  };
  if (path === '/api/device' && req.method === 'GET') return sendJson(res, 200, device);
  if (path === '/api/device' && req.method === 'PUT') {
    for (const [key, value] of Object.entries(body ?? {})) {
      if (!(key in device.settings)) return sendJson(res, 400, { error: `No conozco ${key}.` });
      device.settings[key] = value;
      pend(key);
    }
    return sendJson(res, 200, device);
  }
  if (path === '/api/device/reboot' && req.method === 'POST') {
    if (body?.cancel) device.pending = device.pending.filter((k) => k !== 'reboot');
    else pend('reboot');
    return sendJson(res, 200, device);
  }
  if (path === '/api/device/wifi' && req.method === 'POST') {
    const ops = device.wifi.pending;
    if (body?.op === 'cancel') device.wifi.pending = ops.filter((op) => op.id !== body.id);
    else if (body?.op === 'add' || body?.op === 'remove') {
      if (!body.ssid) return sendJson(res, 400, { error: 'Falta el nombre de la red.' });
      // La contraseña no se guarda ni se devuelve (como la API de verdad).
      device.wifi.pending = [...ops.filter((op) => op.ssid !== body.ssid), { id: nextRev++, op: body.op, ssid: body.ssid }];
      applySoon();
    } else return sendJson(res, 400, { error: 'op tiene que ser add, remove o cancel.' });
    return sendJson(res, 200, device);
  }
  return sendJson(res, 404, { error: 'No existe.' });
}

async function api(req, res, path) {
  if (DELAY_MS) await sleep(DELAY_MS);
  if (path === '/api/health' && req.method === 'GET') return sendJson(res, 200, { status: 'ok', version: 'dev' });
  if (path === '/api/voice/ticket') return voice.handleTicket(req, res, sendJson);
  if (!authorized(req)) return sendJson(res, 401, { error: 'Falta el token o no es válido.' });

  if (path === '/api/settings') {
    if (req.method === 'GET') return sendJson(res, 200, store.settings);
    if (req.method === 'PUT') {
      const body = await readJson(req).catch(() => null);
      if (!body || typeof body !== 'object' || Array.isArray(body)) return sendJson(res, 400, { error: 'Se esperaba un objeto JSON.' });
      if (body.voice_preset !== undefined && !VOICES.some((v) => v.id === body.voice_preset)) {
        return sendJson(res, 422, { error: `No existe la voz ${body.voice_preset}.` });
      }
      store.settings = { ...store.settings, ...body };
      return sendJson(res, 200, store.settings);
    }
  }
  if (path.startsWith('/api/device')) return deviceApi(req, res, path);
  if (path === '/api/voices' && req.method === 'GET') return sendJson(res, 200, VOICES);
  if (path === '/api/firmware/versions' && req.method === 'GET') return sendJson(res, 200, store.versions);
  if (path === '/api/firmware/ota-target' && req.method === 'GET') {
    const target = store.versions.find((v) => v.is_ota_target);
    return sendJson(res, 200, { version: target?.version ?? null, expected_ota_url: OTA_URL });
  }
  if (path === '/api/firmware/ota-target' && req.method === 'POST') {
    const body = await readJson(req).catch(() => null);
    const found = store.versions.find((v) => v.version === body?.version);
    if (!found) return sendJson(res, 404, { error: 'No existe esa versión.' });
    for (const v of store.versions) v.is_ota_target = v === found;
    return sendJson(res, 200, found);
  }
  if (path === '/api/firmware/upload' && req.method === 'POST') {
    let form;
    try {
      form = await readForm(req);
    } catch {
      return sendJson(res, 400, { error: 'Se esperaba multipart/form-data.' });
    }
    const merged = form.get('merged');
    const app = form.get('app');
    const versionJson = form.get('version_json');
    if (!(merged instanceof Blob) || !(app instanceof Blob) || !(versionJson instanceof Blob)) {
      return sendJson(res, 400, { error: 'Faltan archivos: merged, app y version_json.' });
    }
    let info;
    try {
      info = JSON.parse(await versionJson.text());
    } catch {
      return sendJson(res, 400, { error: 'version.json no es JSON.' });
    }
    const version = String(info?.version ?? '');
    if (!VERSION_RE.test(version)) return sendJson(res, 400, { error: 'Versión inválida.' });
    if (info?.ota_url !== OTA_URL) return sendJson(res, 400, { error: `El firmware tiene que preguntarle a ${OTA_URL} (ota_url).` });
    if (store.versions.some((v) => v.version === version)) return sendJson(res, 409, { error: `La versión ${version} ya existe.` });
    const appBytes = Buffer.from(await app.arrayBuffer());
    const mergedBytes = Buffer.from(await merged.arrayBuffer());
    const base = `firmware/${version}`;
    store.files.set(`${base}/merged-binary.bin`, { type: TYPES['.bin'], data: mergedBytes });
    store.files.set(`${base}/xiaozhi.bin`, { type: TYPES['.bin'], data: appBytes });
    store.files.set(`${base}/manifest.json`, { type: TYPES['.json'], data: Buffer.from(JSON.stringify(manifestFor(version), null, 2)) });
    const item = {
      version,
      date: new Date().toISOString(),
      changelog: info.changelog ?? '',
      size: appBytes.length,
      sha256: createHash('sha256').update(appBytes).digest('hex'),
      manifest_url: `/files/${base}/manifest.json`,
      ota_url: `/files/${base}/xiaozhi.bin`,
      is_ota_target: false,
      ota_check_url: info.ota_url,
    };
    store.versions.push(item);
    return sendJson(res, 201, item);
  }
  return sendJson(res, 404, { error: 'No existe.' });
}

async function files(req, res, path) {
  const rel = decodeURIComponent(path.slice('/files/'.length));
  if (rel.startsWith('voices/')) {
    const name = rel.slice('voices/'.length);
    if (!/^[\w.-]+\.mp3$/.test(name)) return sendJson(res, 404, { error: 'No existe.' });
    try {
      const data = await readFile(join(SAMPLES, name));
      res.writeHead(200, { 'Content-Type': TYPES['.mp3'], 'Content-Length': data.length });
      return res.end(data);
    } catch {
      return sendJson(res, 404, { error: 'No existe.' });
    }
  }
  const file = store.files.get(rel);
  if (!file) return sendJson(res, 404, { error: 'No existe.' });
  res.writeHead(200, { 'Content-Type': file.type, 'Content-Length': file.data.length, 'Cache-Control': 'no-store' });
  res.end(file.data);
}

async function staticFile(req, res, path) {
  const rel = path === '/' ? 'index.html' : decodeURIComponent(path.slice(1));
  const full = normalize(join(STUDIO, rel));
  const blocked = /(^|[\\/])(tools|test|node_modules)([\\/]|$)|package\.json$|README\.md$/i.test(rel);
  if (!full.startsWith(STUDIO.endsWith(sep) ? STUDIO : STUDIO + sep) || blocked) return sendJson(res, 404, { error: 'No existe.' });
  try {
    const info = await stat(full);
    if (!info.isFile()) return sendJson(res, 404, { error: 'No existe.' });
    const data = await readFile(full);
    res.writeHead(200, { 'Content-Type': TYPES[extname(full)] || 'application/octet-stream', 'Cache-Control': 'no-cache' });
    res.end(data);
  } catch {
    sendJson(res, 404, { error: 'No existe.' });
  }
}

const server = createServer(async (req, res) => {
  const path = new URL(req.url, 'http://127.0.0.1').pathname;
  securityHeaders(res, path.startsWith('/face/'));
  try {
    if (path.startsWith('/api/')) await api(req, res, path);
    else if (path.startsWith('/files/')) await files(req, res, path);
    else if (req.method === 'GET' || req.method === 'HEAD') await staticFile(req, res, path);
    else sendJson(res, 405, { error: 'Método no permitido.' });
  } catch (err) {
    console.error(err);
    if (!res.headersSent) sendJson(res, 500, { error: 'Error del servidor de desarrollo.' });
  }
  console.log(`${req.method} ${path} ${res.statusCode}`);
});

server.on('upgrade', (req, socket) => {
  console.log(`UPGRADE ${new URL(req.url, 'http://127.0.0.1').pathname}`);
  voice.handleUpgrade(req, socket);
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`Clawdin Studio (desarrollo) en http://127.0.0.1:${PORT}/`);
  console.log(`Token de esta sesión: ${TOKEN}`);
});
