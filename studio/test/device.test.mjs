// Lo que toca la placa y los archivos: consola serie, instalador (con un
// esptool falso), MD5, .zip, imágenes de ESP-IDF y validación de builds.

import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
import { test } from 'node:test';
import { crc32 as zlibCrc32 } from 'node:zlib';

import { classifyBuildFiles, filesFromZip, indexOfBytes, looksLikeZip, otaUrlMarker, validateBuild } from '../js/build-files.js';
import { checkFullImage, findAppDescriptor, inspectImage, readAppDescriptor } from '../js/esp-image.js';
import { downloadBytes, fetchManifest, flashFirmware, FlashError, macFromLog, pickBuild, validateManifest } from '../js/flasher.js';
import { md5Hex } from '../js/md5.js';
import { cleanLine, createSerialHub, LineSplitter, logLevel, SerialMonitor } from '../js/serial.js';
import { crc32, extractZipEntry, listZip } from '../js/zip.js';
import { appImage, buildZip, fakeEsptool, fakeSerialPort, json, mergedImage, mockFetch, OTA_URL, tick, versionJsonText } from './helpers.mjs';

// ---------------------------------------------------------------- consola

test('líneas: \\n, \\r\\n y \\r, aunque lleguen cortadas', () => {
  const s = new LineSplitter();
  assert.deepEqual(s.push('hola\r'), ['hola']);
  assert.deepEqual(s.push('\nchau\nmed'), ['chau'], 'el \\n que sigue a un \\r no agrega una línea vacía');
  assert.deepEqual(s.push('io\r\n\r\nfin'), ['medio', '']);
  assert.equal(s.partial, 'fin');
  assert.equal(s.flush(), 'fin');
  assert.deepEqual(s.push('a\rb\n'), ['a', 'b']);
});

test('logs de ESP-IDF: sin colores ANSI y con nivel', () => {
  const line = cleanLine('\x1b[0;31mE (1234) wifi: falló\x1b[0m');
  assert.equal(line, 'E (1234) wifi: falló');
  assert.equal(logLevel(line), 'E');
  assert.equal(logLevel('W (12:34:56.789) ota: ojo'), 'W');
  assert.equal(logLevel("Guru Meditation Error: Core  1 panic'ed"), 'E');
  assert.equal(logLevel('rst:0x1 (POWERON),boot:0x8 (SPI_FAST_FLASH_BOOT)'), '');
});

test('monitor: lee, pausa, guarda y cierra el puerto', async () => {
  const port = fakeSerialPort({ chunks: ['\x1b[0;32mI (10) boot: hola\x1b[0m\r\n', 'E (20) app: ', 'ups\r\n'] });
  const monitor = new SerialMonitor({ idleFlushMs: 0, now: () => new Date(2026, 9, 4, 23, 5, 1, 7) });
  const events = [];
  monitor.subscribe((e) => events.push(e.type));
  await monitor.open(port, { baudRate: 115200 });
  assert.deepEqual(port.opened, { baudRate: 115200, bufferSize: 65536 });
  await tick();
  assert.deepEqual(monitor.lines.map((l) => [l.level, l.text]), [
    ['S', 'Conectado a 115200 baudios.'],
    ['I', 'I (10) boot: hola'],
    ['E', 'E (20) app: ups'],
  ]);
  monitor.pause();
  port.push('W (30) x: en pausa\n');
  await tick();
  assert.equal(monitor.pendingLines.length, 1);
  const shown = [];
  monitor.subscribe((e) => e.type === 'lines' && shown.push(...e.lines.map((l) => l.text)));
  monitor.resume();
  assert.deepEqual(shown, ['W (30) x: en pausa']);
  const text = monitor.toText({ timestamps: true });
  assert.match(text, /^\[23:05:01\.007\] -- Conectado a 115200 baudios\.\n\[23:05:01\.007\] I \(10\) boot: hola\n/);
  assert.ok(await monitor.resetBoard());
  assert.deepEqual(port.signals, [
    { dataTerminalReady: false, requestToSend: true },
    { dataTerminalReady: false, requestToSend: false },
  ]);
  await monitor.close();
  assert.equal(port.closed, true);
  assert.equal(monitor.state, 'idle');
  assert.ok(events.includes('state') && events.includes('paused'));
  monitor.clear();
  assert.equal(monitor.toText(), '');
});

test('monitor: si se desconecta la placa, lo dice y libera el puerto', async () => {
  const port = fakeSerialPort({ chunks: ['sin salto'] });
  const monitor = new SerialMonitor({ idleFlushMs: 0 });
  await monitor.open(port);
  await tick();
  port.end();
  await tick();
  assert.equal(monitor.state, 'idle');
  assert.equal(port.closed, true);
  const texts = monitor.lines.map((l) => l.text);
  assert.ok(texts.includes('sin salto'), 'lo que quedó sin \\n no se pierde');
  assert.match(texts.at(-1), /Se cortó la conexión/);
});

test('hub: recuerda el puerto y suelta la consola para instalar', async () => {
  const port = fakeSerialPort();
  const hub = createSerialHub({ nav: { userAgent: 'Chrome/131', serial: { requestPort: async () => port } }, monitor: new SerialMonitor({ idleFlushMs: 0 }) });
  assert.equal(await hub.requestPort(), port);
  assert.equal(hub.lastPort, port);
  await hub.monitor.open(port);
  assert.equal(await hub.releasePort(), true);
  assert.equal(port.closed, true);
  assert.equal(await hub.releasePort(), false);
});

// ---------------------------------------------------------------- binarios

test('md5 igual al de Node', () => {
  for (const size of [0, 1, 55, 56, 63, 64, 65, 1000, 65_537]) {
    const data = new Uint8Array(randomBytes(size));
    assert.equal(md5Hex(data), createHash('md5').update(data).digest('hex'), `tamaño ${size}`);
  }
  assert.equal(md5Hex(new TextEncoder().encode('abc')), '900150983cd24fb0d6963f7d28e17f72');
});

test('zip: guardado, deflate, CRC y .zip adentro de otro', async () => {
  const app = appImage({ version: '2.0.0' });
  const zip = buildZip([
    { name: 'build/', data: '', method: 0 },
    { name: 'build/merged-binary.bin', data: mergedImage({ app }) },
    { name: 'build/xiaozhi.bin', data: app },
    { name: 'version.json', data: '{"version":"2.0.0"}', method: 0 },
    { name: 'leeme.txt', data: 'hola' },
  ]);
  assert.ok(looksLikeZip(zip));
  const entries = listZip(zip);
  assert.equal(entries.length, 5);
  assert.equal(entries[0].isDirectory, true);
  assert.deepEqual(await extractZipEntry(zip, entries[2]), app);
  assert.equal(crc32(app), zlibCrc32(app) >>> 0);
  const files = await filesFromZip(zip);
  assert.deepEqual(files.map((f) => f.name), ['merged-binary.bin', 'xiaozhi.bin', 'version.json']);
  const outer = buildZip([{ name: 'xiaozhi_clawdin_abc.zip', data: zip, method: 0 }]);
  assert.deepEqual((await filesFromZip(outer)).map((f) => f.name), ['merged-binary.bin', 'xiaozhi.bin', 'version.json']);
  const broken = zip.slice();
  const dataStart = 30 + 'build/'.length + 30 + 'build/merged-binary.bin'.length + 4;
  broken[dataStart] ^= 0xff;
  await assert.rejects(extractZipEntry(broken, listZip(broken)[1]), /dañado/);
  assert.throws(() => listZip(new Uint8Array(100)), /No es un \.zip válido/);
});

test('imágenes de ESP-IDF: app, imagen completa y chip', () => {
  const app = appImage({ version: '1.4.2', project: 'xiaozhi' });
  const desc = readAppDescriptor(app);
  assert.deepEqual(
    { version: desc.version, projectName: desc.projectName, idf: desc.idfVersion, chip: desc.chipId },
    { version: '1.4.2', projectName: 'xiaozhi', idf: 'v6.1', chip: 9 },
  );
  const merged = mergedImage({ app });
  const info = inspectImage(merged);
  assert.equal(info.app, null);
  assert.equal(info.partitionTable, true);
  assert.equal(info.embeddedApp.offset, 0x20000);
  assert.equal(findAppDescriptor(merged).version, '1.4.2');
  assert.equal(checkFullImage(merged), null);
  assert.match(checkFullImage(app), /la app sola/);
  assert.match(checkFullImage(mergedImage({ chip: 5 })), /ESP32-C3/);
  assert.match(checkFullImage(mergedImage({ partitionTable: false })), /tabla de particiones/);
  assert.match(checkFullImage(new Uint8Array(64)), /no es una imagen de ESP32/);
});

test('builds: clasificación por nombre y validación cruzada', () => {
  const slots = classifyBuildFiles([
    { name: 'out/bootloader/bootloader.bin' },
    { name: 'out/partition_table/partition-table.bin' },
    { name: 'out/ota_data_initial.bin' },
    { name: 'out/generated_assets.bin' },
    { name: 'out/otra_app.bin' },
    { name: 'out/xiaozhi.bin' },
    { name: 'out/merged-binary.bin' },
    { name: 'version.json' },
    { name: '__MACOSX/._xiaozhi.bin' },
  ]);
  assert.equal(slots.merged.name, 'out/merged-binary.bin');
  assert.equal(slots.app.name, 'out/xiaozhi.bin', 'xiaozhi.bin gana a otras apps');
  assert.equal(slots.versionJson.name, 'version.json');
  assert.equal(slots.ignored.length, 5);

  const app = appImage({ version: '1.4.2' });
  const ok = validateBuild({ merged: mergedImage({ app }), app, versionJsonText: versionJsonText({ version: '1.4.2', changelog: ['a'] }), expectedOtaUrl: OTA_URL });
  assert.deepEqual(ok.errors, []);
  assert.equal(ok.version, '1.4.2');
  assert.deepEqual(ok.changelog, ['a']);
  assert.equal(ok.otaUrl, OTA_URL);

  const swapped = validateBuild({ merged: app, app: mergedImage({ app }), versionJsonText: versionJsonText({ version: '1.4.2' }) });
  assert.ok(swapped.errors.some((e) => /pusiste la imagen completa/.test(e)));
  assert.ok(swapped.errors.some((e) => /pusiste la app sola/.test(e)));

  const badVersion = validateBuild({ merged: mergedImage({ app }), app, versionJsonText: versionJsonText({ version: '1.4.2-beta' }) });
  assert.ok(badVersion.errors.some((e) => /no sirve para el OTA/.test(e)));

  const otherBuild = validateBuild({ merged: mergedImage({ app: appImage({ version: '1.4.1' }) }), app, versionJsonText: versionJsonText({ version: '1.4.2' }) });
  assert.ok(otherBuild.errors.some((e) => /builds distintos/.test(e)));

  const wrongChip = validateBuild({ merged: mergedImage({ app }), app: appImage({ version: '1.4.2', chip: 5 }), versionJsonText: versionJsonText({ version: '1.4.2' }) });
  assert.ok(wrongChip.errors.some((e) => /ESP32-C3/.test(e)));

  // El servidor no acepta un build sin versión: la página tampoco.
  const noVersionField = validateBuild({ merged: mergedImage({ app }), app, versionJsonText: versionJsonText({ changelog: 'x' }) });
  assert.ok(noVersionField.errors.some((e) => /no tiene el campo "version"/.test(e)));

  const missing = validateBuild({ versionJsonText: 'no es json' });
  assert.equal(missing.errors.length, 3);
});

test('builds: la misma versión pero otra app adentro de la imagen completa (otra variante)', () => {
  const app = appImage({ version: '1.4.2' });
  const otherVariant = appImage({ version: '1.4.2', fill: 0x22 });
  const check = validateBuild({ merged: mergedImage({ app: otherVariant }), app, versionJsonText: versionJsonText({ version: '1.4.2' }) });
  assert.ok(check.errors.some((e) => /no es igual a la app para el OTA/.test(e)), check.errors.join(' | '));
});

test('builds: el firmware tiene que preguntarle a este servidor por actualizaciones', () => {
  const vendor = 'https://api.tenclass.net/xiaozhi/ota/';
  const app = appImage({ version: '1.4.2' });
  const merged = mergedImage({ app });
  const errorsFor = (fields, { appBytes = app, mergedBytes = merged, expectedOtaUrl = OTA_URL } = {}) =>
    validateBuild({ merged: mergedBytes, app: appBytes, versionJsonText: JSON.stringify({ version: '1.4.2', ...fields }), expectedOtaUrl }).errors.join(' | ');

  assert.match(errorsFor({}), /falta "ota_url"/, 'un build de main sin CLAWDIN_OTA_URL');
  assert.match(errorsFor({ ota_url: 7 }), /"ota_url" tiene que ser un texto/);
  const cloudApp = appImage({ version: '1.4.2', otaUrl: vendor });
  assert.match(errorsFor({ ota_url: vendor }, { appBytes: cloudApp, mergedBytes: mergedImage({ app: cloudApp }) }),
    /le pregunta por actualizaciones a https:\/\/api\.tenclass\.net\/xiaozhi\/ota\/ y este servidor es https:\/\/clawdin\.example\.com/);
  // version.json dice la buena pero la app trae otra (o ninguna, o una más larga que empieza igual).
  for (const otaUrl of [vendor, null, `${OTA_URL}x/`]) {
    const other = appImage({ version: '1.4.2', otaUrl });
    assert.match(errorsFor({ ota_url: OTA_URL }, { appBytes: other, mergedBytes: mergedImage({ app: other }) }), /La app no tiene adentro la URL de OTA/, String(otaUrl));
  }
  // Sin saber la del servidor (una API vieja), igual controla que la app traiga la que dice version.json.
  assert.equal(errorsFor({ ota_url: OTA_URL }, { expectedOtaUrl: null }), '');
  assert.equal(errorsFor({ ota_url: OTA_URL }), '');

  const haystack = new TextEncoder().encode(`xx\0${OTA_URL}\0yy`);
  assert.equal(indexOfBytes(haystack, otaUrlMarker(OTA_URL)), 3);
  assert.equal(indexOfBytes(haystack, otaUrlMarker(`${OTA_URL}x`)), -1);
  assert.equal(indexOfBytes(new Uint8Array([1, 2, 1, 2, 3]), new Uint8Array([1, 2, 3])), 2);
});

// ---------------------------------------------------------------- instalador

const MANIFEST = {
  name: 'Clawdin',
  version: '1.4.2',
  builds: [{ chipFamily: 'ESP32-S3', parts: [{ path: 'merged-binary.bin', offset: 0 }] }],
};

test('manifiesto: validación y elección del build', async () => {
  assert.equal(validateManifest(MANIFEST), null);
  assert.match(validateManifest({ builds: [] }), /no tiene builds/);
  assert.match(validateManifest({ builds: [{ chipFamily: 'ESP32-S3', parts: [{ path: 'x.bin', offset: -1 }] }] }), /offset/);
  const multi = { builds: [{ chipFamily: 'ESP32', parts: [] }, { chipFamily: 'ESP32-S3', serialType: 'cdc', parts: [] }, { chipFamily: 'ESP32-S3', parts: [] }] };
  assert.equal(pickBuild(multi, 'ESP32-S3', 'cdc'), multi.builds[1]);
  assert.equal(pickBuild(multi, 'ESP32-S3', 'uart'), multi.builds[2]);
  assert.equal(pickBuild(multi, 'ESP32-C3'), null);
  const fetch = mockFetch({ 'https://studio.test/files/firmware/1.4.2/manifest.json': () => json(MANIFEST) });
  const { manifest, url } = await fetchManifest('/files/firmware/1.4.2/manifest.json', { fetchFn: fetch, baseUrl: 'https://studio.test/#/firmware' });
  assert.equal(manifest.version, '1.4.2');
  assert.equal(url, 'https://studio.test/files/firmware/1.4.2/manifest.json');
  assert.equal(fetch.calls[0].init.credentials, 'omit', 'los binarios se piden sin credenciales');
  await assert.rejects(fetchManifest('/nada.json', { fetchFn: mockFetch(), baseUrl: 'https://studio.test/' }), (e) => e instanceof FlashError && e.code === 'manifest');
});

test('descarga con avance', async () => {
  const data = new Uint8Array(randomBytes(5000));
  const fetch = mockFetch({ 'https://x.test/a.bin': () => new Response(data, { headers: { 'content-length': String(data.length) } }) });
  const seen = [];
  const out = await downloadBytes('https://x.test/a.bin', { fetchFn: fetch, onProgress: (done, total) => seen.push([done, total]) });
  assert.deepEqual(out, data);
  assert.deepEqual(seen.at(-1), [5000, 5000]);
});

test('instalación completa con un esptool falso', async () => {
  const merged = mergedImage({ app: appImage({ version: '1.4.2' }) });
  const fetch = mockFetch({
    'https://studio.test/files/firmware/1.4.2/manifest.json': () => json(MANIFEST),
    'https://studio.test/files/firmware/1.4.2/merged-binary.bin': () => new Response(merged),
  });
  const { lib, events } = fakeEsptool();
  const steps = [];
  const progress = [];
  const logs = [];
  const port = fakeSerialPort();
  const result = await flashFirmware({
    port,
    manifestUrl: '/files/firmware/1.4.2/manifest.json',
    baseUrl: 'https://studio.test/',
    fetchFn: fetch,
    esptool: lib,
    onStep: (s) => steps.push(s),
    onProgress: (p) => progress.push(p),
    onLog: (l) => logs.push(l),
  });
  assert.deepEqual(steps, ['manifest', 'download', 'connect', 'write', 'reset', 'done']);
  assert.equal(result.chip, 'ESP32-S3');
  assert.equal(result.bytes, merged.length);
  assert.deepEqual(events, [
    ['transport', false],
    ['loader', 115200],
    ['main'],
    ['write', [[0, merged.length]], 'function', 'keep', true],
    ['rts', true],
    ['after'],
    ['disconnect'],
  ]);
  const writes = progress.filter((p) => p.step === 'write');
  assert.equal(writes.at(-1).done, merged.length);
  assert.ok(writes.every((p, i) => i === 0 || p.done >= writes[i - 1].done), 'el avance nunca vuelve atrás');
  assert.ok(progress.some((p) => p.step === 'download'));
  assert.equal(logs.map(macFromLog).find(Boolean), 'aa:bb:cc:dd:ee:0f');
});

test('instalación: borrado previo y archivo local', async () => {
  const { lib, events } = fakeEsptool();
  const data = mergedImage();
  await flashFirmware({ port: fakeSerialPort(), images: [{ name: 'local.bin', data, address: 0 }], eraseFirst: true, baudrate: 460800, esptool: lib });
  assert.deepEqual(events.map((e) => e[0]), ['transport', 'loader', 'main', 'erase', 'write', 'rts', 'after', 'disconnect']);
  assert.equal(events[1][1], 460800);
});

test('instalación: si la placa no responde, pide BOOT y cierra el puerto', async () => {
  const fetch = mockFetch({
    'https://studio.test/m.json': () => json(MANIFEST),
    'https://studio.test/merged-binary.bin': () => new Response(new Uint8Array(8)),
  });
  const { lib, events } = fakeEsptool({ mainError: new Error('Failed to connect with the device') });
  await assert.rejects(
    flashFirmware({ port: fakeSerialPort(), manifestUrl: '/m.json', baseUrl: 'https://studio.test/', fetchFn: fetch, esptool: lib }),
    (err) => err instanceof FlashError && err.code === 'connect_failed' && /BOOT/.test(err.message),
  );
  assert.deepEqual(events.at(-1), ['disconnect']);
  assert.ok(!events.some((e) => e[0] === 'write'));

  const busy = Object.assign(new Error('Failed to open serial port.'), { name: 'NetworkError' });
  await assert.rejects(
    flashFirmware({ port: fakeSerialPort(), images: [{ name: 'a', data: new Uint8Array(4), address: 0 }], esptool: fakeEsptool({ mainError: busy }).lib }),
    (err) => err.code === 'port_busy',
  );
});

test('instalación: otro chip o fallas al grabar', async () => {
  const fetch = mockFetch({
    'https://studio.test/m.json': () => json(MANIFEST),
    'https://studio.test/merged-binary.bin': () => new Response(new Uint8Array(8)),
  });
  const c3 = fakeEsptool({ chipName: 'ESP32-C3' });
  await assert.rejects(
    flashFirmware({ port: fakeSerialPort(), manifestUrl: '/m.json', baseUrl: 'https://studio.test/', fetchFn: fetch, esptool: c3.lib }),
    (err) => err.code === 'wrong_chip' && /ESP32-C3/.test(err.message),
  );
  assert.ok(c3.events.some((e) => e[0] === 'after'), 'igual se reinicia la placa');

  const md5 = fakeEsptool({ writeError: new Error('MD5 of file does not match data in flash!') });
  await assert.rejects(
    flashFirmware({ port: fakeSerialPort(), images: [{ name: 'a', data: new Uint8Array(4), address: 0 }], esptool: md5.lib }),
    (err) => err.code === 'verify_failed',
  );
  const lost = fakeEsptool({ writeError: new Error('The device has been lost.') });
  await assert.rejects(
    flashFirmware({ port: fakeSerialPort(), images: [{ name: 'a', data: new Uint8Array(4), address: 0 }], esptool: lost.lib }),
    (err) => err.code === 'device_lost',
  );
  const notFound = mockFetch({ 'https://studio.test/m.json': () => json(MANIFEST) });
  await assert.rejects(
    flashFirmware({ port: fakeSerialPort(), manifestUrl: '/m.json', baseUrl: 'https://studio.test/', fetchFn: notFound, esptool: fakeEsptool().lib }),
    (err) => err.code === 'download' && /404/.test(err.message),
  );
});
