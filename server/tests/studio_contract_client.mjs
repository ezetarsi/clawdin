// El cliente de verdad de Clawdin Studio (studio/js) contra la API de verdad.
//
// Lo corren test_studio_contract.py (server/tests) y test_studio_pipeline.py
// (tools/ci/tests) con la API levantada en 127.0.0.1:
//
//   node studio_contract_client.mjs <base_url> <token> <carpeta del build> <app de otra versión> [texto del changelog]
//
// La carpeta es lo que deja la CI en dist/ (o el .zip del artefacto ya abierto):
// la imagen completa, la app, version.json y otros archivos que el Studio tiene
// que ignorar. Usa los mismos módulos que la página: el cliente de la API, los
// controladores de Inicio, Voz y Actualizaciones, el validador de builds y la
// parte del instalador que lee el manifiesto y baja los binarios. Si algo no
// encaja, tira (código 1); si no, imprime un JSON con lo que vio.

import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import { basename, join } from 'node:path';

import { ApiError, createApi } from '../../studio/js/api.js';
import { classifyBuildFiles, validateBuild } from '../../studio/js/build-files.js';
import { downloadBytes, fetchManifest, pickBuild } from '../../studio/js/flasher.js';
import { createDeviceController } from '../../studio/js/sections/device-common.js';
import { loadHomeStatus } from '../../studio/js/sections/home.js';
import { createUpdatesController } from '../../studio/js/sections/updates.js';
import { createVoiceController, DEFAULT_VOICE } from '../../studio/js/sections/voice.js';

const [base, token, buildDir, otherAppPath, changelogText] = process.argv.slice(2);
assert.ok(base && token && buildDir && otherAppPath,
  'uso: node studio_contract_client.mjs <base_url> <token> <carpeta> <app de otra versión> [changelog]');

const sameBytes = (a, b) => a.length === b.length && a.every((value, i) => value === b[i]);
const absolute = (url) => new URL(url, base).toString();
const apiBase = new URL('/api', base).toString();
const report = {};

let unauthorized = 0;
const api = createApi({ baseUrl: apiBase, getToken: () => token, onUnauthorized: () => unauthorized++ });

// ---------------------------------------------------------------- entrada con token
assert.equal(await api.verifyToken(token), true, 'el token bueno entra');
assert.equal(await api.verifyToken('x'.repeat(40)), false, 'un token equivocado no entra');
assert.equal(unauthorized, 0, 'verifyToken no cierra la sesión');
const intruder = createApi({ baseUrl: apiBase, getToken: () => 'y'.repeat(40), onUnauthorized: () => unauthorized++ });
await assert.rejects(intruder.listVoices(), (err) => err instanceof ApiError && err.code === 'unauthorized' && err.status === 401);
assert.equal(unauthorized, 1, 'un 401 cierra la sesión del Studio');

// ---------------------------------------------------------------- Inicio
const home = {};
await loadHomeStatus(api, home, () => {});
assert.equal(home.health.status, 'ok');
assert.match(home.health.version ?? '', /^\d+\.\d+\.\d+$/, 'Inicio muestra la versión de la API (api_version)');
assert.equal(home.voice.status, 'ok', String(home.voice.error));
assert.equal(home.voice.id, DEFAULT_VOICE);
assert.equal(home.voice.isDefault, true, 'sin elegir nada, la voz es la de fábrica');
assert.equal(home.firmware.status, 'ok', String(home.firmware.error));
assert.equal(home.firmware.latest, null, 'todavía no hay versiones');
report.health_version = home.health.version;

// ---------------------------------------------------------------- Voz
const voice = createVoiceController(api);
await voice.load();
assert.equal(voice.state.status, 'ready', String(voice.state.error));
assert.equal(voice.state.active, DEFAULT_VOICE);
assert.ok(voice.state.voices.some((v) => v.id === DEFAULT_VOICE), 'wall_e_3 está en la lista');
for (const v of voice.state.voices) {
  assert.ok(v.label && v.sample_url, `la voz ${v.id} tiene nombre y muestra`);
  const res = await fetch(absolute(v.sample_url));
  assert.equal(res.status, 200, `muestra de ${v.id}`);
  assert.equal(res.headers.get('content-type'), 'audio/mpeg');
  assert.ok((await res.arrayBuffer()).byteLength > 1000, `muestra de ${v.id} vacía`);
}
const chosen = voice.state.voices.find((v) => v.id === 'chiquitin_tomas') ?? voice.state.voices.find((v) => v.id !== DEFAULT_VOICE);
const choice = await voice.choose(chosen.id);
assert.equal(choice.changed, true);
assert.equal(voice.state.active, chosen.id);
assert.equal(voice.state.isDefault, false, 'elegida desde el Studio');
const again = createVoiceController(api); // como al volver a entrar a la sección
await again.load();
assert.equal(again.state.active, chosen.id, 'el servidor recuerda la voz');
report.voices = voice.state.voices.map((v) => v.id);
report.chosen_voice = chosen.id;

// ---------------------------------------------------------------- Actualizaciones: subir el build
const names = (await readdir(buildDir)).sort();
const items = await Promise.all(names.map(async (name) => ({
  name, bytes: new Uint8Array(await readFile(join(buildDir, name))), from: 'artefacto.zip',
})));
const slots = classifyBuildFiles(items);
assert.ok(slots.merged && slots.app && slots.versionJson, `no reconocí los tres archivos en ${names.join(', ')}`);
report.classified = { merged: slots.merged.name, app: slots.app.name, version_json: slots.versionJson.name };
const declared = JSON.parse(new TextDecoder().decode(slots.versionJson.bytes));
const version = declared.version;

const updates = createUpdatesController(api);
await updates.load();
assert.equal(updates.state.status, 'ready', String(updates.state.error));
assert.deepEqual(updates.state.versions, []);
updates.addFiles(items);
const check = updates.state.upload.check;
assert.deepEqual(check.errors, [], 'el validador de la página acepta el build');
assert.equal(check.version, version);
assert.ok(updates.canUpload());
assert.equal(await updates.upload(), version);
assert.equal(updates.state.versions.length, 1);
const [published] = updates.state.versions;
assert.equal(published.version, version);
assert.equal(published.is_ota_target, false, 'subir no la ofrece por OTA');
assert.equal(published.board, declared.board ?? 'clawdin-amoled-1.75');
if (changelogText) assert.ok(String(published.changelog).includes(changelogText), `changelog: ${published.changelog}`);
assert.ok(published.date && !Number.isNaN(Date.parse(published.date)), 'fecha ISO');
assert.equal(published.size, slots.app.bytes.length, 'size es el de la app (lo que baja el OTA)');

// La misma versión otra vez: 409 con el mensaje del servidor.
const asFile = (item) => new File([item.bytes], item.name);
await assert.rejects(
  api.uploadFirmware({ merged: asFile(slots.merged), app: asFile(slots.app), versionJson: asFile(slots.versionJson) }),
  (err) => err instanceof ApiError && err.status === 409 && /no se pisan/.test(err.detail ?? ''),
);

// Una app de otra versión: la página la frena antes de subir y, si igual llega, la API también.
const otherApp = new Uint8Array(await readFile(otherAppPath));
const mismatched = validateBuild({
  merged: slots.merged.bytes, app: otherApp, versionJsonText: new TextDecoder().decode(slots.versionJson.bytes),
});
assert.ok(mismatched.errors.some((e) => /Tienen que coincidir/.test(e)), mismatched.errors.join(' | '));
await assert.rejects(
  api.uploadFirmware({
    merged: asFile(slots.merged),
    app: new File([otherApp], basename(otherAppPath)),
    versionJson: new File([new TextEncoder().encode(JSON.stringify({ ...declared, version: '99.0.0' }))], 'version.json'),
  }),
  (err) => err instanceof ApiError && err.status === 400 && /coincidir/.test(err.detail ?? ''),
);

// ---------------------------------------------------------------- destino del OTA
await updates.setTarget(version);
assert.equal(updates.target()?.version, version);
const listed = await api.listFirmwareVersions();
assert.equal(listed.length, 1);
assert.equal(listed[0].is_ota_target, true);
report.published = listed[0];

// ---------------------------------------------------------------- Firmware: lo que hace el instalador antes de tocar la placa
const { manifest, url: manifestUrl } = await fetchManifest(published.manifest_url, { baseUrl: base });
const build = pickBuild(manifest, 'ESP32-S3');
assert.ok(build, 'el manifiesto tiene un build para ESP32-S3');
assert.equal(build.parts.length, 1);
assert.equal(build.parts[0].offset, 0, 'la imagen completa va en 0x0');
const image = await downloadBytes(new URL(build.parts[0].path, manifestUrl).toString());
assert.ok(sameBytes(image, slots.merged.bytes), 'baja la misma imagen completa que se subió');
const app = await downloadBytes(absolute(published.ota_url));
assert.ok(sameBytes(app, slots.app.bytes), 'la app publicada es la que se subió');
report.manifest = manifest;
report.version = version;

// ---------------------------------------------------------------- Personalidad, Dispositivo y Redes WiFi
const settingsPage = createDeviceController(api, { withSettings: true });
await settingsPage.load();
assert.equal(settingsPage.state.status, 'ready', String(settingsPage.state.error));
assert.equal(settingsPage.state.device.last_seen, null, 'Clawdin todavía no se conectó');
assert.deepEqual(settingsPage.state.settings.personality, { tone: 'normal', talk: 'normal' });
await settingsPage.saveSettings('personality', { personality: { tone: 'gracioso', talk: 'poco' } });
assert.equal(settingsPage.state.settings.voice_preset, report.chosen_voice, 'guardar la personalidad no toca la voz');
await settingsPage.save('mode', () => api.saveDevice({ drama_mode: true, night: { enabled: true, start: 22, end: 7 } }));
await settingsPage.save('levels', () => api.saveDevice({ volume: 35 }));
await settingsPage.save('reboot', () => api.rebootDevice());
const wifiPassword = 'secreto-del-contrato-1';
await settingsPage.save('add', () => api.changeWifi({ op: 'add', ssid: 'Casa', password: wifiPassword }));
const device = await api.getDevice();
assert.deepEqual(device.pending, ['volume', 'drama_mode', 'night', 'reboot']);
assert.deepEqual(device.wifi.pending.map((op) => [op.op, op.ssid]), [['add', 'Casa']]);
assert.ok(!JSON.stringify(device).includes(wifiPassword), 'la contraseña nunca vuelve a la página');
await assert.rejects(
  api.changeWifi({ op: 'add', ssid: 'Casa', password: 'corta' }),
  (err) => err instanceof ApiError && err.status === 400,
);
report.device = device;
report.wifi_password = wifiPassword;

console.log(JSON.stringify(report));
