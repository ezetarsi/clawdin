// Personalidad y horarios, Dispositivo y Redes WiFi: el cliente de /api/device,
// los controladores y el HTML que arman (sin DOM).

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createApi, normalizeDevice } from '../js/api.js';
import { SECTIONS } from '../js/app.js';
import { createDeviceController, formatUtcOffset, renderConnection, timeAgo } from '../js/sections/device-common.js';
import { batteryText, changedLevels, renderDevice } from '../js/sections/device.js';
import { describeNight, readForm, renderPersonality } from '../js/sections/personality.js';
import { networkRows, renderWifi, validateNetwork } from '../js/sections/wifi.js';
import { json, mockFetch } from './helpers.mjs';

const NOW = Date.parse('2026-11-02T12:00:00Z');

const DEVICE = {
  last_seen: '2026-11-02T11:40:00Z',
  device_id: 'aa:bb:cc:dd:ee:ff',
  firmware_version: '1.4.0',
  battery: { level: 82, charging: true },
  timezone_offset: -3,
  settings: { volume: 30, brightness: 70, drama_mode: true, night: { enabled: true, start: 22, end: 7 } },
  reported: { volume: 60, brightness: 70, drama_mode: false, night: { enabled: true, start: 23, end: 8 } },
  pending: ['volume', 'drama_mode', 'night'],
  errors: { night: 'Clawdin no contestó a tiempo: se vuelve a probar la próxima vez que se conecte.' },
  missing_tools: [],
  wifi: {
    current: 'Casa',
    signal: 'strong',
    saved: ['Casa', 'Oficina <b>'],
    pending: [{ id: 5, op: 'add', ssid: 'Nueva' }, { id: 6, op: 'remove', ssid: 'Oficina <b>' }],
  },
  limits: { ssid_bytes: 32, password_min: 8, password_max: 64 },
};

const SETTINGS = {
  voice_preset: 'timido_tomas',
  voice_preset_source: 'default',
  default_voice_preset: 'timido_tomas',
  personality: { tone: 'tierno', talk: 'poco' },
  device_name: 'Clawdin <del escritorio>',
  updated_at: null,
};

function setup(routes) {
  const fetch = mockFetch(routes);
  return { fetch, api: createApi({ fetch, XMLHttpRequest: null, getToken: () => 'tok-1234567890' }) };
}

function form(values) {
  return { get: (name) => (name in values ? values[name] : null) };
}

const ready = (extra = {}) => ({ status: 'ready', device: normalizeDevice(DEVICE), settings: SETTINGS, saving: null, error: null, ...extra });

// ---------------------------------------------------------------- API

test('las tres secciones tienen su vista de verdad (no más "Próximamente")', () => {
  for (const id of ['personalidad', 'dispositivo', 'wifi']) {
    assert.equal(typeof SECTIONS[id], 'function');
    assert.doesNotMatch(String(SECTIONS[id]), /mountSoon/);
  }
});

test('GET /api/device se normaliza y tolera datos raros', async () => {
  const { api, fetch } = setup({ 'GET /api/device': () => json(DEVICE) });
  const device = await api.getDevice();
  assert.equal(fetch.calls[0].headers.Authorization, 'Bearer tok-1234567890');
  assert.equal(device.firmware_version, '1.4.0');
  assert.deepEqual(device.settings.night, { enabled: true, start: 22, end: 7 });
  assert.deepEqual(device.wifi.pending, [{ id: 5, op: 'add', ssid: 'Nueva' }, { id: 6, op: 'remove', ssid: 'Oficina <b>' }]);

  const odd = normalizeDevice({
    settings: { volume: 140, brightness: 'mucho', drama_mode: 'sí', night: { start: 25, end: 8 } },
    battery: { level: 'x' },
    wifi: { saved: 'Casa', pending: [{ id: '1', op: 'add', ssid: 'x' }, { id: 2, op: 'rename', ssid: 'y' }] },
    pending: ['volume', 3],
  });
  assert.deepEqual(odd.settings, { volume: 100, brightness: null, drama_mode: null, night: null });
  assert.equal(odd.battery, null);
  assert.equal(odd.wifi.saved, null);
  assert.deepEqual(odd.wifi.pending, []);
  assert.deepEqual(odd.pending, ['volume']);
  assert.equal(normalizeDevice(null).last_seen, null);
  assert.deepEqual(normalizeDevice({ settings: { night: { enabled: true, start: 5, end: 5 } } }).settings.night, { enabled: false, start: 5, end: 5 });
});

test('PUT /api/device, reinicio y WiFi mandan JSON a sus rutas', async () => {
  const { api, fetch } = setup({
    'PUT /api/device': () => json(DEVICE),
    'POST /api/device/reboot': () => json(DEVICE),
    'POST /api/device/wifi': () => json(DEVICE),
  });
  await api.saveDevice({ volume: 30 });
  await api.rebootDevice();
  await api.rebootDevice({ cancel: true });
  await api.changeWifi({ op: 'add', ssid: 'Casa', password: 'secreto-123' });
  assert.deepEqual(fetch.calls.map((c) => `${c.method} ${c.url}`), [
    'PUT /api/device', 'POST /api/device/reboot', 'POST /api/device/reboot', 'POST /api/device/wifi',
  ]);
  assert.deepEqual(fetch.calls.map((c) => JSON.parse(c.body)), [
    { volume: 30 }, {}, { cancel: true }, { op: 'add', ssid: 'Casa', password: 'secreto-123' },
  ]);
  for (const call of fetch.calls) assert.equal(call.headers['Content-Type'], 'application/json');
});

// ---------------------------------------------------------------- comunes

test('cuándo se conectó, en castellano', () => {
  assert.equal(timeAgo('2026-11-02T11:59:30Z', NOW), 'hace un momento');
  assert.equal(timeAgo('2026-11-02T11:59:00Z', NOW), 'hace 1 minuto');
  assert.equal(timeAgo('2026-11-02T11:40:00Z', NOW), 'hace 20 minutos');
  assert.equal(timeAgo('2026-11-02T09:00:00Z', NOW), 'hace 3 horas');
  assert.equal(timeAgo('2026-11-01T10:00:00Z', NOW), 'ayer');
  assert.equal(timeAgo('2026-10-30T10:00:00Z', NOW), 'hace 3 días');
  assert.match(timeAgo('2026-09-01T10:00:00Z', NOW), /^el /);
  assert.equal(timeAgo('cualquiera', NOW), '');
  assert.equal(formatUtcOffset(-3), 'UTC−3');
  assert.equal(formatUtcOffset(5.5), 'UTC+5:30');
  assert.equal(formatUtcOffset(0), 'UTC');
  assert.equal(formatUtcOffset(null), '');
});

test('el aviso dice que se aplica la próxima vez que se conecte y cuándo se conectó', () => {
  const seen = String(renderConnection(normalizeDevice(DEVICE), NOW));
  assert.match(seen, /la próxima vez que Clawdin se conecte/);
  assert.match(seen, /Hola Clawdin/);
  assert.match(seen, /hace 20 minutos/);
  const never = String(renderConnection(normalizeDevice({}), NOW));
  assert.match(never, /todavía no se conectó/);
  assert.match(never, /notice-warn/);
});

test('el controlador guarda y se queda con lo que contesta el servidor', async () => {
  const saved = { ...DEVICE, pending: ['volume'] };
  const { api } = setup({
    'GET /api/device': () => json(DEVICE),
    'GET /api/settings': () => json(SETTINGS),
    'PUT /api/device': () => json(saved),
    'PUT /api/settings': (call) => json({ ...SETTINGS, ...JSON.parse(call.body) }),
  });
  const controller = createDeviceController(api, { withSettings: true });
  await controller.load();
  assert.equal(controller.state.status, 'ready');
  assert.equal(controller.state.settings.device_name, SETTINGS.device_name);
  assert.equal(await controller.save('x', () => api.saveDevice({ volume: 10 })), true);
  assert.deepEqual(controller.state.device.pending, ['volume']);
  assert.equal(controller.state.saving, null);
  await controller.saveSettings('y', { personality: { tone: 'serio', talk: 'normal' } });
  assert.equal(controller.state.settings.personality.tone, 'serio');
  assert.equal(controller.state.settings.voice_preset, 'timido_tomas', 'manda el objeto entero, como Voz');

  const broken = createDeviceController(setup({}).api);
  await broken.load();
  assert.equal(broken.state.status, 'error');
});

// ---------------------------------------------------------------- Personalidad y horarios

test('personalidad: lo elegido marcado, lo pendiente avisado y los recordatorios como "todavía no"', () => {
  const out = String(renderPersonality(ready(), NOW));
  assert.match(out, /name="tone" value="tierno" checked/);
  assert.match(out, /name="talk" value="poco" checked/);
  assert.match(out, /name="mode" value="drama" checked/);
  assert.match(out, /<option value="22" selected>22:00<\/option>/);
  assert.match(out, /<option value="7" selected>07:00<\/option>/);
  assert.match(out, /name="enabled" checked/);
  assert.equal((out.match(/Se aplica cuando se conecte/g) || []).length, 2, 'modo y horario de noche');
  assert.match(out, /no contestó a tiempo/);
  assert.match(out, /Lo que tenía la última vez que se conectó: De 23:00 a 08:00/);
  assert.match(out, /Recordatorios y pomodoros con horario <span class="badge badge-soon">Todavía no<\/span>/);
  assert.match(out, /vale desde su próxima respuesta/);
  assert.match(String(renderPersonality({ status: 'loading' })), /role="status"/);
  assert.match(String(renderPersonality({ status: 'error', error: new Error('se cayó') })), /data-action="reload"/);
});

test('personalidad: sin datos del aparato, el horario de siempre (23 a 8) y modo oficina', () => {
  const out = String(renderPersonality(ready({ device: normalizeDevice({}), settings: {} }), NOW));
  assert.match(out, /name="tone" value="normal" checked/);
  assert.match(out, /name="mode" value="oficina" checked/);
  assert.match(out, /<option value="23" selected>/);
  assert.match(out, /<option value="8" selected>/);
  assert.equal(describeNight({ enabled: false, start: 0, end: 0 }), 'Sin horario de noche: de día todo el día.');
});

test('personalidad: lo que mandan los formularios', () => {
  assert.deepEqual(readForm('personality', form({ tone: 'gracioso', talk: 'mucho' })), { personality: { tone: 'gracioso', talk: 'mucho' } });
  assert.deepEqual(readForm('mode', form({ mode: 'drama' })), { drama_mode: true });
  assert.deepEqual(readForm('mode', form({ mode: 'oficina' })), { drama_mode: false });
  assert.deepEqual(readForm('night', form({ enabled: 'on', start: '22', end: '6' })), { night: { enabled: true, start: 22, end: 6 } });
  assert.deepEqual(readForm('night', form({ start: '22', end: '6' })), { night: { enabled: false, start: 22, end: 6 } });
  assert.deepEqual(readForm('night', form({ enabled: 'on', start: '3', end: '3' })), { night: { enabled: false, start: 3, end: 3 } });
});

// ---------------------------------------------------------------- Dispositivo

test('dispositivo: estado de la última conexión, nombre escapado y lo pendiente', () => {
  const out = String(renderDevice(ready(), NOW));
  assert.match(out, /<h2 id="estado-titulo">Clawdin &lt;del escritorio&gt;<\/h2>/);
  assert.match(out, /hace 20 minutos/);
  assert.match(out, /<dt>Firmware<\/dt><dd>1\.4\.0<\/dd>/);
  assert.match(out, /<dt>Batería<\/dt><dd>82 %, cargando<\/dd>/);
  assert.match(out, /<dt>Volumen<\/dt><dd>60 %<\/dd>/, 'lo que tenía, no lo pedido');
  assert.match(out, /Casa <span class="muted">\(buena señal\)<\/span>/);
  assert.match(out, /UTC−3/);
  assert.match(out, /name="volume" min="0" max="100" step="5" value="30"/, 'el control muestra lo pedido');
  assert.match(out, /Se aplica cuando se conecte/);
  assert.match(out, /data-action="reboot"/);
  assert.match(out, /value="Clawdin &lt;del escritorio&gt;"/);
  assert.equal(batteryText(null), null);
});

test('dispositivo: sin conexión todavía, y con un reinicio pendiente que se puede cancelar', () => {
  const never = String(renderDevice(ready({ device: normalizeDevice({}), settings: {} }), NOW));
  assert.match(never, /Nunca, todavía/);
  assert.match(never, /Todavía no lo sé/);
  assert.match(never, /<h2 id="estado-titulo">Clawdin<\/h2>/);
  const pending = String(renderDevice(ready({ device: normalizeDevice({ ...DEVICE, pending: ['reboot'] }) }), NOW));
  assert.match(pending, /se va a reiniciar la próxima vez que se conecte/);
  assert.match(pending, /data-action="cancel-reboot"/);
  assert.doesNotMatch(pending, /data-action="reboot"/);
});

test('dispositivo: sólo manda el nivel que se movió', () => {
  const device = normalizeDevice(DEVICE);
  assert.deepEqual(changedLevels(device, form({ volume: '30', brightness: '70' })), {});
  assert.deepEqual(changedLevels(device, form({ volume: '45', brightness: '70' })), { volume: 45 });
  const unknown = normalizeDevice({});
  assert.deepEqual(changedLevels(unknown, form({ volume: '70', brightness: '75' })), {}, 'los de fábrica sin tocar no se mandan');
  assert.deepEqual(changedLevels(unknown, form({ volume: '70', brightness: '100' })), { brightness: 100 });
});

test('dispositivo: firmware viejo avisa que hay que actualizar', () => {
  const out = String(renderDevice(ready({ device: normalizeDevice({ ...DEVICE, missing_tools: ['self.clawdin.get_settings'] }) }), NOW));
  assert.match(out, /no sabe hacer algunas de estas cosas/);
  assert.match(out, /href="#\/actualizaciones"/);
});

// ---------------------------------------------------------------- Redes WiFi

test('wifi: las guardadas, cuál usa y lo pendiente, todo escapado', () => {
  const rows = networkRows(normalizeDevice(DEVICE));
  assert.deepEqual(rows.map((r) => [r.ssid, r.inUse, r.saved, r.pending?.op ?? null]), [
    ['Casa', true, true, null],
    ['Oficina <b>', false, true, 'remove'],
    ['Nueva', false, false, 'add'],
  ]);
  const out = String(renderWifi(ready(), NOW));
  assert.match(out, /Ahora usa <strong>Casa<\/strong>/);
  assert.match(out, /Oficina &lt;b&gt;/);
  assert.doesNotMatch(out, /Oficina <b>/);
  assert.match(out, /badge-ok">En uso/);
  assert.match(out, /Se borra cuando se conecte/);
  assert.match(out, /Nueva · se aplica cuando se conecte/);
  assert.match(out, /data-action="cancel" data-id="5"/);
  assert.match(out, /data-action="remove" data-ssid="Casa"/);
  assert.match(out, /type="password" id="red-clave" name="password" autocomplete="new-password"/);
  assert.match(out, /sólo hasta que Clawdin la toma/);
});

test('wifi: sin datos todavía', () => {
  const out = String(renderWifi(ready({ device: normalizeDevice({}) }), NOW));
  assert.match(out, /Todavía no sé qué redes tiene/);
});

test('wifi: el formulario controla lo mismo que el servidor', () => {
  assert.equal(validateNetwork('', 'secreto-123'), 'Escribí el nombre de la red.');
  assert.match(validateNetwork('x'.repeat(33), ''), /muy largo/);
  assert.match(validateNetwork('ñ'.repeat(17), ''), /muy largo/, 'el límite es en bytes');
  assert.equal(validateNetwork('Casa', ''), null, 'red abierta');
  assert.match(validateNetwork('Casa', 'corta'), /entre 8 y 64/);
  assert.match(validateNetwork('Casa', 'x'.repeat(65)), /entre 8 y 64/);
  assert.match(validateNetwork('Casa', 'contraseña1'), /acentos/);
  assert.equal(validateNetwork('Casa', 'secreto-123'), null);
});
