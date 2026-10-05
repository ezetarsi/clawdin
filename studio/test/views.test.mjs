// Vistas y controladores, sin DOM: el HTML que generan y los pedidos que hacen.

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createApi } from '../js/api.js';
import { renderLogin, renderNav, renderShell, SECTIONS } from '../js/app.js';
import { escapeHtml, html, raw, safeUrl } from '../js/dom.js';
import { compareVersions, formatBytes, isValidVersion, renderChangelog, sortVersionsDesc } from '../js/format.js';
import { clawdLogo, CLAWD, pixelRects } from '../js/pixel.js';
import { buildHash, parseHash, ROUTES } from '../js/router.js';
import { healthVersion, renderHome, renderStatus, summarizeFirmware } from '../js/sections/home.js';
import { renderFirmwarePage, renderProgress, renderVersionPicker, runFlash, session } from '../js/sections/firmware.js';
import { renderSoon } from '../js/sections/soon.js';
import { compareWithPublished, createUpdatesController, renderUploadActions, renderVersions } from '../js/sections/updates.js';
import { createVoiceController, DEFAULT_VOICE, isDefaultVoice, renderVoices } from '../js/sections/voice.js';
import { renderConsolePage } from '../js/sections/console.js';
import { serialSupport } from '../js/serial.js';
import { FlashError } from '../js/flasher.js';
import { connectFace, faceFrame } from '../js/ui.js';
import { appImage, json, mergedImage, mockFetch, OTA_URL, versionJsonText } from './helpers.mjs';

const VERSIONS = [
  { version: '1.2.0', date: '2026-10-01T10:00:00Z', changelog: '- Arregla <script>alert(1)</script>\n- Otra cosa', size: 2_000_000, sha256: 'ab'.repeat(32), manifest_url: '/files/firmware/1.2.0/manifest.json', ota_url: '/files/firmware/1.2.0/xiaozhi.bin', is_ota_target: false },
  { version: '1.10.0', date: '2026-10-04T10:00:00Z', changelog: ['Nueva cara'], size: 2_100_000, sha256: 'cd'.repeat(32), manifest_url: '/files/firmware/1.10.0/manifest.json', ota_url: 'javascript:alert(1)', is_ota_target: false },
  { version: '1.1.0', date: '2026-09-01T10:00:00Z', changelog: '', size: 1_900_000, sha256: '', manifest_url: null, ota_url: null, is_ota_target: true },
];

function studioApi(routes) {
  const fetch = mockFetch(routes);
  return { fetch, api: createApi({ fetch, XMLHttpRequest: null, getToken: () => 'tok-1234567890' }) };
}

test('html escapa lo interpolado y deja pasar lo marcado como seguro', () => {
  const out = String(html`<p title="${'"><img src=x onerror=1>'}">${'<b>hola</b>'} ${raw('<i>ok</i>')} ${['a', '<', html`<br>`]}</p>`);
  assert.equal(out, '<p title="&quot;&gt;&lt;img src=x onerror=1&gt;">&lt;b&gt;hola&lt;/b&gt; <i>ok</i> a&lt;<br></p>');
  assert.equal(escapeHtml(null), '');
  assert.equal(String(html`${null}${undefined}${false}${0}`), '0');
});

test('safeUrl sólo deja http(s) y rutas relativas', () => {
  assert.equal(safeUrl('/files/a.mp3', 'https://x.test/'), '/files/a.mp3');
  assert.equal(safeUrl('https://cdn.test/a.mp3', 'https://x.test/'), 'https://cdn.test/a.mp3');
  assert.equal(safeUrl('javascript:alert(1)', 'https://x.test/'), null);
  assert.equal(safeUrl('data:text/html,hi', 'https://x.test/'), null);
  assert.equal(safeUrl('', 'https://x.test/'), null);
  assert.equal(safeUrl(null), null);
});

test('versiones: como las compara xiaozhi', () => {
  assert.equal(compareVersions('1.10.0', '1.9.9'), 1);
  assert.equal(compareVersions('1.2', '1.2.0'), -1, 'la más larga gana');
  assert.equal(compareVersions('2.0.0', '2.0.0'), 0);
  assert.equal(compareVersions('1.0.0', 'beta'), 1, 'las no numéricas van al final');
  assert.deepEqual(sortVersionsDesc(VERSIONS).map((v) => v.version), ['1.10.0', '1.2.0', '1.1.0']);
  assert.equal(isValidVersion('1.2.3'), true);
  assert.equal(isValidVersion('1.2.3-beta'), false);
  assert.equal(isValidVersion('v1.2'), false);
  // Las mismas que acepta el servidor (VERSION_RE de firmware.py): de 2 a 4 números de hasta 5 cifras.
  for (const ok of ['0.0.0.1', '1.2', '99999.0.1.2']) assert.equal(isValidVersion(ok), true, ok);
  for (const bad of ['1', '01.2', '1.02.0', '1.2.3.4.5', '123456.0', '1..2']) assert.equal(isValidVersion(bad), false, bad);
});

test('formatos en castellano', () => {
  assert.equal(formatBytes(512), '512 B');
  assert.equal(formatBytes(1536), '1,5 KB');
  assert.equal(formatBytes(9.8 * 1024 * 1024), '9,8 MB');
  const log = String(renderChangelog('## Nuevo\n- uno\n* dos\nTexto <b>suelto</b>'));
  assert.match(log, /<p class="changelog-title">Nuevo<\/p>/);
  assert.match(log, /<ul><li>uno<\/li><li>dos<\/li><\/ul>/);
  assert.match(log, /Texto &lt;b&gt;suelto&lt;\/b&gt;/);
  assert.match(String(renderChangelog('')), /Sin notas/);
});

test('router por hash', () => {
  assert.deepEqual(parseHash('#/firmware?version=1.2.0'), { path: '/firmware', params: { version: '1.2.0' } });
  assert.deepEqual(parseHash(''), { path: '/', params: {} });
  assert.deepEqual(parseHash('#/voz/'), { path: '/voz', params: {} });
  assert.equal(buildHash('/consola', { abrir: '1', nada: '' }), '#/consola?abrir=1');
  for (const route of ROUTES) assert.equal(typeof SECTIONS[route.id], 'function', `falta la sección ${route.id}`);
});

test('el logo es Clawd con rectángulos', () => {
  const rects = pixelRects(CLAWD);
  assert.ok(rects.some((r) => r.ch === 'e'), 'tiene ojos');
  assert.equal(rects.filter((r) => r.y === 4 && r.ch === '#')[0].w, 16, 'las pinzas ocupan todo el ancho');
  const svg = String(clawdLogo({ size: 20, title: 'Clawd' }));
  assert.match(svg, /^<svg class="logo" viewBox="0 0 16 10" width="32" height="20"/);
  assert.match(svg, /role="img" aria-label="Clawd"/);
});

test('entrada: campo de token accesible; menú con la sección actual', () => {
  const login = String(renderLogin({ message: 'Venció <la sesión>' }));
  assert.match(login, /<label for="token">Token del Studio<\/label>/);
  assert.match(login, /id="token" name="token" type="password"/);
  assert.match(login, /Venció &lt;la sesión&gt;/);
  // Clawdin vivo arriba del título, como botón para hacerle cosquillas.
  assert.match(login, /<div class="login-logo"><button type="button" class="mascot" data-mascot[^>]*aria-label="Hacele cosquillas a Clawdin"><svg[^>]*width="89\.6" height="56"/);
  assert.equal((login.match(/data-mascot/g) || []).length, 1);
  const nav = String(renderNav('voz'));
  assert.equal((nav.match(/aria-current="page"/g) || []).length, 1);
  assert.match(nav, /href="#\/voz" class="nav-link" aria-current="page"/);
  assert.match(nav, /Próximamente/);
});

test('barra: Clawdin vivo al lado del link al inicio, no adentro', () => {
  const shell = String(renderShell('dark'));
  assert.match(shell, /<div class="brand"><button type="button" class="mascot mascot-brand" data-mascot[^>]*aria-label="Hacele cosquillas a Clawdin">/);
  assert.match(shell, /<\/button><a class="brand-link" href="#\/">Clawdin <strong>Studio<\/strong><\/a><\/div>/);
  for (const link of shell.match(/<a\s[\s\S]*?<\/a>/g)) assert.ok(!/<button/.test(link), 'sin botones dentro de links');
  assert.match(shell, /width="38\.4" height="24"/);
  assert.match(String(renderShell('light')), /aria-label="Usar el tema oscuro"/);
  // Un control para frenar a Clawdin (WCAG 2.2.2), apretado si ya está quieto.
  assert.match(shell, /<button type="button" class="btn btn-ghost btn-icon" data-action="mascot-quiet" aria-pressed="false" aria-label="Dejar quieto a Clawdin"/);
  assert.match(String(renderShell('dark', { quiet: true })), /data-action="mascot-quiet" aria-pressed="true"/);
});

test('inicio: un Clawdin grande para hacerle cosquillas, con su pista', () => {
  const home = String(renderHome());
  assert.match(home, /<div class="home-hero">\s*<header class="page-head">\s*<h1 tabindex="-1">Clawdin Studio<\/h1>/);
  assert.match(home, /<div class="home-mascot">\s*<button type="button" class="mascot mascot-hero" data-mascot[^>]*><svg[^>]*width="140\.8" height="88"/);
  assert.match(home, /<p class="mascot-hint" aria-hidden="true">Hacele cosquillas<\/p>/);
  assert.equal((home.match(/data-mascot/g) || []).length, 1);
});

test('próximamente: personalidad, dispositivo y WiFi', () => {
  for (const id of ['personalidad', 'dispositivo', 'wifi']) {
    const out = String(renderSoon(id));
    assert.match(out, /Próximamente/);
    assert.match(out, /llega en la v2/);
  }
  assert.ok(ROUTES.filter((r) => r.group === 'v2').every((r) => ['personalidad', 'dispositivo', 'wifi'].includes(r.id)));
});

test('actualizaciones: destino OTA marcado, changelog escapado, URLs peligrosas fuera', () => {
  const out = String(renderVersions({ status: 'ready', versions: sortVersionsDesc(VERSIONS), busy: null }));
  assert.match(out, /Destino OTA: <strong>1\.1\.0<\/strong>/);
  assert.match(out, /Hay una más nueva \(1\.10\.0\) sin marcar/);
  assert.equal((out.match(/Es el destino OTA/g) || []).length, 1);
  assert.match(out, /data-version="1\.1\.0"\s+data-key="ota-1\.1\.0" aria-disabled="true">/);
  assert.match(out, /data-version="1\.10\.0"\s+data-key="ota-1\.10\.0" aria-disabled="false">/);
  assert.ok(!out.includes('<script>'), 'el changelog no inyecta HTML');
  assert.match(out, /&lt;script&gt;/);
  assert.ok(!out.includes('javascript:'), 'un ota_url javascript: no se muestra');
  assert.match(out, /href="#\/firmware\?version=1\.10\.0"/);
  assert.match(out, /La más nueva/);
  const empty = String(renderVersions({ status: 'ready', versions: [], busy: null }));
  assert.match(empty, /Todavía no hay versiones/);
});

test('actualizaciones: a dónde le pregunta cada firmware y de qué placa es', () => {
  const versions = [
    { ...VERSIONS[0], board: 'clawdin-amoled-1.75c', variant: 'clawdin-amoled-1.75c', ota_check_url: OTA_URL },
    { ...VERSIONS[2], board: 'clawdin-amoled-1.75', variant: null, ota_check_url: 'https://api.tenclass.net/xiaozhi/ota/' },
  ];
  const out = String(renderVersions({ status: 'ready', versions, busy: null, expectedOtaUrl: OTA_URL }));
  assert.match(out, /clawdin-amoled-1\.75c/);
  assert.ok(!/variante clawdin-amoled-1\.75c/.test(out), 'si la variante es la placa, no se repite');
  assert.match(out, /Le pregunta por actualizaciones a <code>https:\/\/clawdin\.example\.com\/xiaozhi\/ota\/<\/code>/);
  assert.equal((out.match(/no le pregunta a este servidor/g) || []).length, 1, 'sólo la que le pregunta a otro');
});

test('actualizaciones: el controlador marca el destino y recarga', async () => {
  let target = '1.1.0';
  const { api, fetch } = studioApi({
    'GET /api/firmware/versions': () => json(VERSIONS.map((v) => ({ ...v, is_ota_target: v.version === target }))),
    'POST /api/firmware/ota-target': ({ body }) => {
      target = JSON.parse(body).version;
      return json({ ok: true });
    },
  });
  const controller = createUpdatesController(api);
  await controller.load();
  assert.equal(controller.target().version, '1.1.0');
  assert.equal(controller.state.expectedOtaUrl, null, 'sin la URL del servidor (404) sigue andando');
  await controller.setTarget('1.10.0');
  assert.equal(controller.target().version, '1.10.0');
  assert.deepEqual(fetch.calls.map((c) => `${c.method} ${c.url}`), [
    'GET /api/firmware/versions',
    'GET /api/firmware/ota-target',
    'POST /api/firmware/ota-target',
    'GET /api/firmware/versions',
    'GET /api/firmware/ota-target',
  ]);
});

test('actualizaciones: la URL de OTA del servidor frena un firmware compilado para otro', async () => {
  const { api, fetch } = studioApi({
    'GET /api/firmware/versions': () => json(VERSIONS),
    'GET /api/firmware/ota-target': () => json({ version: '1.1.0', expected_ota_url: OTA_URL }),
  });
  const controller = createUpdatesController(api);
  await controller.load();
  assert.equal(controller.state.expectedOtaUrl, OTA_URL);
  const vendor = 'https://api.tenclass.net/xiaozhi/ota/';
  const app = appImage({ version: '1.11.0', otaUrl: vendor });
  controller.addFiles([
    { name: 'merged-binary.bin', bytes: mergedImage({ app }) },
    { name: 'xiaozhi.bin', bytes: app },
    { name: 'version.json', bytes: new TextEncoder().encode(JSON.stringify({ version: '1.11.0', ota_url: vendor })) },
  ]);
  assert.equal(controller.canUpload(), false);
  assert.match(controller.state.upload.check.errors.join(' '), /api\.tenclass\.net.*este servidor es https:\/\/clawdin\.example\.com/);
  await controller.load();
  assert.equal(fetch.calls.filter((c) => c.url === '/api/firmware/ota-target').length, 1, 'la URL se pide una vez');
});

test('actualizaciones: subir un build válido', async () => {
  const uploads = [];
  const { api } = studioApi({
    'GET /api/firmware/versions': () => json(VERSIONS),
    'POST /api/firmware/upload': ({ body }) => {
      uploads.push(body);
      return json({ version: '1.11.0' }, 201);
    },
  });
  const controller = createUpdatesController(api);
  await controller.load();
  const app = appImage({ version: '1.11.0' });
  controller.addFiles([
    { name: 'merged-binary.bin', bytes: mergedImage({ app }) },
    { name: 'xiaozhi.bin', bytes: app },
    { name: 'version.json', bytes: new TextEncoder().encode(versionJsonText({ version: '1.11.0', changelog: '- algo' })) },
    { name: 'bootloader.bin', bytes: new Uint8Array(10) },
  ]);
  assert.deepEqual(controller.state.upload.check.errors, []);
  assert.deepEqual(controller.state.upload.ignored, ['bootloader.bin']);
  assert.equal(controller.canUpload(), true);
  assert.match(String(renderUploadActions(controller.state.upload, true)), /Subir la versión 1\.11\.0/);
  const version = await controller.upload();
  assert.equal(version, '1.11.0');
  assert.equal(uploads.length, 1);
  assert.equal(uploads[0].get('merged').name, 'merged-binary.bin');
  assert.equal(controller.state.upload.done.version, '1.11.0');
  assert.equal(controller.state.upload.files.app, null, 'después de subir se limpia');
});

test('actualizaciones: versiones que no coinciden bloquean la subida', async () => {
  const { api } = studioApi({ 'GET /api/firmware/versions': () => json(VERSIONS) });
  const controller = createUpdatesController(api);
  await controller.load();
  controller.addFiles([
    { name: 'merged-binary.bin', bytes: mergedImage({ app: appImage({ version: '1.11.0' }) }) },
    { name: 'xiaozhi.bin', bytes: appImage({ version: '1.11.0' }) },
    { name: 'version.json', bytes: new TextEncoder().encode(versionJsonText({ version: '1.12.0' })) },
  ]);
  assert.equal(controller.canUpload(), false);
  assert.match(controller.state.upload.check.errors.join(' '), /actualizando en cada arranque/);
  const warn = compareWithPublished({ version: '1.0.0', warnings: [], errors: [] }, VERSIONS);
  assert.match(warn.warnings.join(' '), /No es más nueva que el destino OTA actual \(1\.1\.0\)/);
  // Una versión que ya está: el servidor siempre contesta 409, así que ni se intenta.
  const repeated = compareWithPublished({ version: '1.2.0', warnings: [], errors: [] }, VERSIONS);
  assert.match(repeated.errors.join(' '), /ya está publicada y el servidor no la va a aceptar/);
  assert.ok(!/reemplaz/.test([...repeated.errors, ...repeated.warnings].join(' ')));
});

test('voz: elige con PUT de la configuración completa y marca la activa', async () => {
  const puts = [];
  const { api } = studioApi({
    'GET /api/voices': () => json([
      { id: 'timido_tomas', label: 'Tímido', description: 'La elegida', sample_url: '/files/voices/f.mp3' },
      { id: 'wall_e_3', label: 'Wall-E 3', description: 'La primera elegida', sample_url: '/files/voices/0.mp3' },
      { id: 'pompita_elena', label: 'Pompita <Elena>', description: '', sample_url: '/files/voices/h.mp3' },
      { id: 'sin_muestra', label: 'Sin muestra', sample_url: 'javascript:alert(1)' },
    ]),
    'GET /api/settings': () => json({ device_name: 'Clawdin' }),
    'PUT /api/settings': ({ body }) => {
      puts.push(JSON.parse(body));
      return json(JSON.parse(body));
    },
  });
  const controller = createVoiceController(api);
  await controller.load();
  assert.equal(controller.state.active, DEFAULT_VOICE, 'sin voz guardada, la de fábrica');
  let out = String(renderVoices(controller.state));
  assert.match(out, /Activa \(por defecto\)/);
  assert.match(out, /Pompita &lt;Elena&gt;/);
  assert.match(out, /data-id="sin_muestra"[\s\S]*?disabled>[\s\S]*?Sin muestra/, 'una muestra con URL peligrosa no se puede reproducir');
  const result = await controller.choose('pompita_elena');
  assert.equal(result.changed, true);
  assert.deepEqual(puts, [{ device_name: 'Clawdin', voice_preset: 'pompita_elena' }]);
  controller.state.playing = 'wall_e_3';
  out = String(renderVoices(controller.state));
  assert.match(out, /data-id="pompita_elena"\s+data-key="choose-pompita_elena" aria-describedby="voz-pompita_elena" aria-disabled="true">/);
  assert.match(out, /data-key="choose-wall_e_3" aria-describedby="voz-wall_e_3" aria-disabled="false">/);
  assert.match(out, /data-id="wall_e_3" data-key="play-wall_e_3"\s+aria-pressed="true"/);
  assert.equal((out.match(/is-active/g) || []).length, 1);
});

test('voz: con la forma de la API del Studio (voice_preset_source y campos de sólo lectura)', async () => {
  let stored = { voice_preset: 'wall_e_3', voice_preset_source: 'env', default_voice_preset: 'wall_e_3', updated_at: null };
  const puts = [];
  const { api } = studioApi({
    'GET /api/voices': () => json([{ id: 'wall_e_3', label: 'Wall-E 3', is_active: true, is_default: true, tag: '0' }, { id: 'chiquitin_tomas', label: 'Chiquitín' }]),
    'GET /api/settings': () => json(stored),
    'PUT /api/settings': ({ body }) => {
      const sent = JSON.parse(body);
      puts.push(sent);
      stored = { ...stored, voice_preset: sent.voice_preset, voice_preset_source: 'studio', updated_at: '2026-10-05T00:00:00Z' };
      return json(stored);
    },
  });
  const controller = createVoiceController(api);
  await controller.load();
  assert.equal(controller.state.isDefault, true, 'la que viene del .env cuenta como "por defecto"');
  await controller.choose('chiquitin_tomas');
  assert.deepEqual(Object.keys(puts[0]).sort(), ['default_voice_preset', 'updated_at', 'voice_preset', 'voice_preset_source'], 'devuelve el mismo objeto (la API ignora los de sólo lectura)');
  assert.equal(controller.state.active, 'chiquitin_tomas');
  assert.equal(controller.state.isDefault, false);
  assert.equal(isDefaultVoice({}), true);
  assert.equal(isDefaultVoice({ voice_preset: 'h' }), false);
});

test('voz: si el servidor falla, vuelve a la anterior', async () => {
  const { api } = studioApi({
    'GET /api/voices': () => json([{ id: 'wall_e_3' }, { id: 'pompita_elena' }]),
    'GET /api/settings': () => json({ voice_preset: 'wall_e_3' }),
    'PUT /api/settings': () => json({ error: 'no se pudo' }, 500),
  });
  const controller = createVoiceController(api);
  await controller.load();
  await assert.rejects(controller.choose('pompita_elena'), (err) => err.detail === 'no se pudo');
  assert.equal(controller.state.active, 'wall_e_3');
  assert.equal(controller.state.saving, null);
});

test('carita: iframe con sandbox y puente por postMessage', () => {
  const frameHtml = String(faceFrame({ gesture: 'actualizando', theme: 'light' }));
  assert.match(frameHtml, /src="face\/index\.html\?compacto=1&amp;gesto=actualizando&amp;tema=claro"/);
  assert.match(frameHtml, /sandbox="allow-scripts"/);
  assert.ok(!frameHtml.includes('allow-same-origin'));

  const sent = [];
  const contentWindow = { postMessage: (message, target) => sent.push([message, target]) };
  const listeners = [];
  const win = { addEventListener: (type, fn) => listeners.push(fn), removeEventListener: (type, fn) => listeners.splice(listeners.indexOf(fn), 1) };
  const face = connectFace({ contentWindow }, win);
  face.setGesture('risa');
  assert.equal(sent.length, 0, 'antes de "ready" se encola');
  let gestures = null;
  face.onReady((list) => {
    gestures = list;
  });
  listeners[0]({ source: {}, data: { type: 'clawdin:ready', gestures: [{ id: 'x' }] } });
  assert.equal(gestures, null, 'mensajes de otra ventana se ignoran');
  listeners[0]({ source: contentWindow, data: { type: 'clawdin:ready', gestures: [{ id: 'risa', l: 1, label: 'Risa', category: 'conversacion' }, { nada: 1 }] } });
  assert.deepEqual(gestures, [{ id: 'risa', label: 'Risa', category: 'conversacion' }]);
  assert.deepEqual(sent, [[{ type: 'clawdin:gesture', id: 'risa' }, '*']]);
  face.cycle();
  assert.deepEqual(sent.at(-1)[0], { type: 'clawdin:cycle' });
  face.destroy();
  assert.equal(listeners.length, 0);
});

test('inicio: resumen de estado', () => {
  const summary = summarizeFirmware(VERSIONS);
  assert.equal(summary.latest.version, '1.10.0');
  assert.equal(summary.target.version, '1.1.0');
  const out = String(renderStatus({
    health: { status: 'ok', version: '0.9.7' },
    firmware: { status: 'ok', ...summary },
    voice: { status: 'ok', id: 'wall_e_3', label: 'Wall-E 3', isDefault: true },
  }));
  assert.match(out, /En línea/);
  assert.match(out, /Destino OTA: <strong>1\.1\.0<\/strong>/);
  assert.match(out, /Wall-E 3<\/strong> <span class="muted">\(por defecto\)/);
});

test('inicio: la versión del servidor sale de /api/health (la API la manda como api_version)', () => {
  assert.equal(healthVersion({ status: 'ok', service: 'clawdin-studio', api_version: '1.0.0' }), '1.0.0');
  assert.equal(healthVersion({ version: '2.0.0', api_version: '1.0.0' }), '2.0.0');
  assert.equal(healthVersion({ status: 'ok' }), null);
  assert.equal(healthVersion({ api_version: 7 }), null);
  assert.equal(healthVersion(null), null);
});

test('firmware: navegador sin Web Serial, y página sin https', () => {
  const firefox = serialSupport({ nav: { userAgent: 'Mozilla/5.0 (Windows NT 10.0; rv:131.0) Gecko/20100101 Firefox/131.0' }, secure: true });
  assert.equal(firefox.ok, false);
  assert.match(firefox.message, /Firefox no puede usar el puerto USB.*Chrome o Edge/);
  const page = String(renderFirmwarePage(firefox));
  assert.match(page, /Desde acá no se puede instalar/);
  assert.match(page, /data-action="flash" data-key="flash" disabled>/);
  assert.match(page, /modo descarga con BOOT/);
  const iphone = serialSupport({ nav: { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1' }, secure: true });
  assert.match(iphone.message, /iPhone y iPad/);
  const insecure = serialSupport({ nav: { userAgent: 'Chrome/131', serial: { requestPort() {} } }, secure: false });
  assert.equal(insecure.reason, 'insecure');
  const chrome = serialSupport({ nav: { userAgent: 'Mozilla/5.0 Chrome/131.0 Safari/537.36', serial: { requestPort() {} } }, secure: true });
  assert.equal(chrome.ok, true);
  assert.equal(chrome.browser.name, 'Chrome');
  const edge = serialSupport({ nav: { userAgent: 'Mozilla/5.0 Chrome/131.0 Safari/537.36 Edg/131.0', userAgentData: { brands: [{ brand: 'Microsoft Edge' }] }, serial: { requestPort() {} } }, secure: true });
  assert.equal(edge.browser.name, 'Edge');
  assert.match(String(renderConsolePage(firefox)), /role="alert"/);
});

test('firmware: selector de versiones', () => {
  const versions = sortVersionsDesc(VERSIONS);
  const out = String(renderVersionPicker({ status: 'ready', versions, error: null, selected: '1.1.0' }));
  assert.match(out, /<option value="1\.10\.0">1\.10\.0 · la más nueva<\/option>/);
  assert.match(out, /<option value="1\.1\.0" selected>1\.1\.0 · destino OTA<\/option>/);
  assert.match(out, /no tiene manifiesto/);
  assert.match(String(renderVersionPicker({ status: 'ready', versions: [], error: null })), /Todavía no hay versiones/);
});

test('firmware: la instalación va marcando pasos, y una falla de conexión ofrece BOOT', async () => {
  const steps = ['manifest', 'download', 'connect', 'write', 'reset', 'done'];
  const fakeFlash = async ({ onStep, onProgress, onLog }) => {
    for (const step of steps) {
      onStep(step);
      if (step === 'connect') onLog('MAC: AA:BB:CC:DD:EE:0F');
      if (step === 'write') onProgress({ step: 'write', done: 50, total: 100 });
    }
    return { chip: 'ESP32-S3', bytes: 100, ms: 2500 };
  };
  const remembered = [];
  const result = await runFlash({ hub: { rememberPort: (p) => remembered.push(p) }, port: 'puerto', manifestUrl: '/m.json', label: 'la versión 1.2.0', erase: false, baudrate: 115200, flash: fakeFlash });
  assert.equal(result.bytes, 100);
  assert.equal(session.mac, 'aa:bb:cc:dd:ee:0f');
  assert.deepEqual([...session.done].sort(), ['connect', 'download', 'reset', 'write']);
  assert.deepEqual(remembered, ['puerto']);
  const ok = String(renderProgress(session));
  assert.match(ok, /¡Listo!/);
  assert.match(ok, /aa:bb:cc:dd:ee:0f/);
  assert.match(ok, /href="#\/consola\?abrir=1"/);

  const failing = async ({ onStep }) => {
    onStep('manifest');
    onStep('download');
    onStep('connect');
    throw new FlashError('connect_failed', 'La placa no respondió.', { cause: new Error('Failed to connect with the device') });
  };
  assert.equal(await runFlash({ port: 'p', manifestUrl: '/m.json', label: 'x', erase: true, baudrate: 115200, flash: failing }), null);
  assert.equal(session.error.code, 'connect_failed');
  assert.equal(session.error.detail, 'Failed to connect with the device');
  const bad = String(renderProgress(session));
  assert.match(bad, /No se pudo instalar/);
  assert.match(bad, /Cómo entrar al modo descarga con BOOT/);
  assert.match(bad, /is-done[^>]*>\s*<span class="step-dot" aria-hidden="true"><\/span>Bajar el firmware/);
  assert.match(bad, /is-error[^>]*>\s*<span class="step-dot" aria-hidden="true"><\/span>Conectar con la placa/);
  assert.match(bad, /Borrar el chip/, 'con borrado, el paso aparece');
});

test('firmware: avisa que toda instalación por USB borra el WiFi', () => {
  const chrome = serialSupport({ nav: { userAgent: 'Mozilla/5.0 Chrome/131.0 Safari/537.36', serial: { requestPort() {} } }, secure: true });
  const page = String(renderFirmwarePage(chrome));
  assert.match(page, /Instalar por USB graba la imagen completa: se pierden el WiFi guardado/);
  assert.match(page, /Cualquier instalación por USB ya deja la memoria como recién grabada/);
  assert.ok(!/Si es la primera vez/.test(page));
});
