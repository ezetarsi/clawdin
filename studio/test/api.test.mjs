// La API del Studio con fetch y XHR de mentira: qué pedidos salen, con qué
// encabezados y cuerpo, y cómo se manejan los errores.

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { ApiError, createApi, UPLOAD_FIELDS } from '../js/api.js';
import { createTokenStore, isPlausibleToken, normalizeToken } from '../js/auth.js';
import { fakeXhrClass, json, mockFetch } from './helpers.mjs';

const TOKEN = 'tok-1234567890';

function setup(routes, extra = {}) {
  const fetch = mockFetch(routes);
  let unauthorized = 0;
  const api = createApi({
    fetch,
    XMLHttpRequest: null,
    getToken: () => TOKEN,
    onUnauthorized: () => unauthorized++,
    ...extra,
  });
  return { api, fetch, unauthorized: () => unauthorized };
}

test('health va sin token; lo demás con Bearer', async () => {
  const { api, fetch } = setup({
    'GET /api/health': () => json({ status: 'ok' }),
    'GET /api/settings': () => json({ voice_preset: 'wall_e_3' }),
  });
  assert.deepEqual(await api.health(), { status: 'ok' });
  assert.deepEqual(await api.getSettings(), { voice_preset: 'wall_e_3' });
  assert.equal(fetch.calls[0].headers.Authorization, undefined);
  assert.equal(fetch.calls[1].headers.Authorization, `Bearer ${TOKEN}`);
  assert.equal(fetch.calls[1].headers.Accept, 'application/json');
  assert.equal(fetch.calls[1].init.cache, 'no-store');
});

test('PUT /api/settings manda JSON', async () => {
  const { api, fetch } = setup({ 'PUT /api/settings': ({ body }) => json(JSON.parse(body)) });
  const out = await api.saveSettings({ voice_preset: 'pompita_elena', other: 1 });
  assert.deepEqual(out, { voice_preset: 'pompita_elena', other: 1 });
  const call = fetch.calls[0];
  assert.equal(call.method, 'PUT');
  assert.equal(call.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(call.body), { voice_preset: 'pompita_elena', other: 1 });
});

test('voces y versiones se normalizan (lista directa u objeto que la envuelve)', async () => {
  const { api } = setup({
    'GET /api/voices': () => json({ voices: [{ id: 'wall_e_3', label: 'Wall-E', sample_url: '/files/a.mp3' }, { id: '' }, { id: 'h' }] }),
    'GET /api/firmware/versions': () => json([
      { version: '1.0.0', size: '1024', is_ota_target: true, manifest_url: '/files/m.json',
        board: 'clawdin-amoled-1.75c', build: { variant: 'clawdin-amoled-1.75c', commit: 'abc' },
        ota_check_url: 'https://clawdin.example.com/xiaozhi/ota/' },
      { version: ' 1.1.0 ', changelog: ['a'], is_ota_target: 'true', build: { variant: 7 }, ota_check_url: '' },
      { nada: 1 },
    ]),
  });
  const voices = await api.listVoices();
  assert.deepEqual(voices.map((v) => v.id), ['wall_e_3', 'h']);
  assert.equal(voices[1].label, 'h');
  assert.equal(voices[1].sample_url, null);
  const versions = await api.listFirmwareVersions();
  assert.equal(versions.length, 2);
  assert.equal(versions[0].size, 1024);
  assert.equal(versions[0].is_ota_target, true);
  assert.equal(versions[0].board, 'clawdin-amoled-1.75c');
  assert.equal(versions[0].variant, 'clawdin-amoled-1.75c');
  assert.equal(versions[0].ota_check_url, 'https://clawdin.example.com/xiaozhi/ota/');
  assert.equal(versions[1].version, '1.1.0');
  assert.equal(versions[1].is_ota_target, false, 'sólo true de verdad cuenta');
  assert.equal(versions[1].variant, null);
  assert.equal(versions[1].ota_check_url, null);
});

test('GET /api/firmware/ota-target trae la URL de OTA que tiene que tener el firmware', async () => {
  const { api, fetch } = setup({
    'GET /api/firmware/ota-target': () => json({ version: null, expected_ota_url: 'https://clawdin.example.com/xiaozhi/ota/' }),
  });
  assert.equal((await api.getOtaTarget()).expected_ota_url, 'https://clawdin.example.com/xiaozhi/ota/');
  assert.equal(fetch.calls[0].headers.Authorization, `Bearer ${TOKEN}`);
  const old = setup({ 'GET /api/firmware/ota-target': () => json({ version: '1.0.0' }) });
  assert.equal((await old.api.getOtaTarget()).expected_ota_url, null);
});

test('una respuesta con forma rara da un ApiError claro', async () => {
  const { api } = setup({ 'GET /api/voices': () => json({ algo: 1 }) });
  await assert.rejects(api.listVoices(), (err) => err instanceof ApiError && err.code === 'bad_response');
});

test('POST /api/firmware/ota-target {version}', async () => {
  const { api, fetch } = setup({ 'POST /api/firmware/ota-target': () => json({ ok: true }) });
  await api.setOtaTarget('1.2.0');
  await api.setOtaTarget('1.3.0', { board: 'clawdin-amoled-1.75c' });
  assert.deepEqual(JSON.parse(fetch.calls[0].body), { version: '1.2.0' });
  assert.deepEqual(JSON.parse(fetch.calls[1].body), { version: '1.3.0', board: 'clawdin-amoled-1.75c' });
  assert.equal(fetch.calls[0].headers.Authorization, `Bearer ${TOKEN}`);
});

test('401 avisa a la app y tira unauthorized', async () => {
  const { api, unauthorized } = setup({ 'GET /api/voices': () => json({ error: 'no' }, 401) });
  await assert.rejects(api.listVoices(), (err) => err.code === 'unauthorized' && err.status === 401);
  assert.equal(unauthorized(), 1);
});

test('verifyToken prueba el token que le pasás, sin cerrar la sesión', async () => {
  const seen = [];
  const { api, unauthorized } = setup({
    'GET /api/settings': ({ headers }) => {
      seen.push(headers.Authorization);
      return headers.Authorization === 'Bearer bueno-123456' ? json({}) : json({ error: 'token' }, 401);
    },
  });
  assert.equal(await api.verifyToken('bueno-123456'), true);
  assert.equal(await api.verifyToken('malo-1234567'), false);
  assert.deepEqual(seen, ['Bearer bueno-123456', 'Bearer malo-1234567']);
  assert.equal(unauthorized(), 0);
});

test('errores: mensaje por código y detalle del servidor', async () => {
  const { api } = setup({
    'GET /api/settings': () => json({ error: 'disco lleno' }, 500),
    'GET /api/voices': () => new Response('<html>502</html>', { status: 502, headers: { 'content-type': 'text/html' } }),
    'GET /api/firmware/versions': () => {
      throw new TypeError('Failed to fetch');
    },
  });
  await assert.rejects(api.getSettings(), (err) => err.status === 500 && err.detail === 'disco lleno' && /servidor tuvo un problema/.test(err.message));
  await assert.rejects(api.listVoices(), (err) => err.status === 502 && err.detail === null);
  await assert.rejects(api.listFirmwareVersions(), (err) => err.code === 'network' && err.status === 0);
});

test('subida con fetch (sin XHR): multipart con los nombres de campo del contrato', async () => {
  const { api, fetch } = setup({ 'POST /api/firmware/upload': () => json({ version: '1.2.0' }, 201) });
  const result = await api.uploadFirmware({
    merged: new File([new Uint8Array([0xe9, 1])], 'merged-binary.bin'),
    app: new Blob([new Uint8Array([0xe9, 2])]),
    versionJson: new File(['{"version":"1.2.0"}'], 'version.json'),
  });
  assert.deepEqual(result, { version: '1.2.0' });
  const call = fetch.calls[0];
  assert.ok(call.body instanceof FormData);
  assert.equal(call.headers['Content-Type'], undefined, 'el boundary lo pone el navegador');
  assert.equal(call.headers.Authorization, `Bearer ${TOKEN}`);
  assert.deepEqual([...call.body.keys()], [UPLOAD_FIELDS.merged, UPLOAD_FIELDS.app, UPLOAD_FIELDS.versionJson]);
  assert.equal(call.body.get('app').name, 'xiaozhi.bin', 'un Blob sin nombre va como xiaozhi.bin');
  assert.equal(await call.body.get('version_json').text(), '{"version":"1.2.0"}');
});

test('subida con XHR: avance, token y respuesta', async () => {
  const Xhr = fakeXhrClass({ status: 201, body: { version: '2.0.0' }, progress: [0.25, 0.75, 1] });
  const { api } = setup({}, { XMLHttpRequest: Xhr });
  const seen = [];
  const result = await api.uploadFirmware(
    { merged: new Blob(['a']), app: new Blob(['b']), versionJson: new Blob(['{}']) },
    { onProgress: (fraction) => seen.push(fraction) },
  );
  assert.deepEqual(result, { version: '2.0.0' });
  assert.deepEqual(seen, [0.25, 0.75, 1]);
  const xhr = Xhr.instances[0];
  assert.equal(xhr.method, 'POST');
  assert.equal(xhr.url, '/api/firmware/upload');
  assert.equal(xhr.headers.Authorization, `Bearer ${TOKEN}`);
  assert.ok(xhr.payload instanceof FormData);
});

test('subida con XHR: 413 da un error entendible', async () => {
  const Xhr = fakeXhrClass({ status: 413, body: { error: 'too big' } });
  const { api } = setup({}, { XMLHttpRequest: Xhr });
  await assert.rejects(
    api.uploadFirmware({ merged: new Blob(['a']), app: new Blob(['b']), versionJson: new Blob(['{}']) }),
    (err) => err.status === 413 && /más grande/.test(err.message),
  );
});

test('la base de la API se puede cambiar', async () => {
  const { api, fetch } = setup({ 'GET /studio/api/health': () => json({ status: 'ok' }) }, { baseUrl: '/studio/api/' });
  await api.health();
  assert.equal(fetch.calls[0].url, '/studio/api/health');
});

test('token: limpieza, validación y guardado tolerante', () => {
  assert.equal(normalizeToken('  Bearer abc123def  \n'), 'abc123def');
  assert.equal(isPlausibleToken('abc123def'), true);
  assert.equal(isPlausibleToken('corto'), false);
  assert.equal(isPlausibleToken('con espacio adentro'), false);
  const broken = {
    getItem() {
      throw new Error('bloqueado');
    },
    setItem() {
      throw new Error('bloqueado');
    },
    removeItem() {
      throw new Error('bloqueado');
    },
  };
  const store = createTokenStore(broken);
  store.set('abc123def');
  assert.equal(store.get(), 'abc123def', 'queda en memoria si el storage no anda');
  store.clear();
  assert.equal(store.get(), null);
  const map = new Map();
  const ok = createTokenStore({ getItem: (k) => map.get(k) ?? null, setItem: (k, v) => map.set(k, v), removeItem: (k) => map.delete(k) });
  ok.set('xyz987654');
  assert.equal(map.get('clawdin-studio-token'), 'xyz987654');
});
