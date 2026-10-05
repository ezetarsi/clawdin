// Consola: mandar una línea a la placa (la configuración del relay de Claude
// Code, docs/relay.md) sin que sus claves queden a la vista ni en el archivo.

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { renderConsolePage } from '../js/sections/console.js';
import { maskSecrets, SerialMonitor } from '../js/serial.js';
import { fakeSerialPort, tick } from './helpers.mjs';

const LINE = `clawdin-relay-config ${Buffer.from(JSON.stringify({ v: 1, pass: 'secreta', key: 'ab'.repeat(32) })).toString('base64')}`;

function writablePort() {
  const port = fakeSerialPort();
  port.written = [];
  port.writable = new WritableStream({
    write(chunk) {
      port.written.push(new TextDecoder().decode(chunk));
    },
  });
  return port;
}

test('relay: la línea de configuración nunca se ve entera', () => {
  assert.equal(maskSecrets(LINE), 'clawdin-relay-config (oculto)');
  const b64 = LINE.split(' ')[1];
  assert.equal(maskSecrets(`clawdin>${b64.slice(0, 40)}`), 'clawdin>(oculto)', 'el eco cortado de la placa');
  assert.equal(maskSecrets('I (10) wifi: conectado'), 'I (10) wifi: conectado');
  assert.equal(maskSecrets('relay: configuración guardada (broker x:8883, clave ab12...)'),
    'relay: configuración guardada (broker x:8883, clave ab12...)');
});

test('relay: la consola manda la línea con \\r\\n y guarda sólo la versión oculta', async () => {
  const port = writablePort();
  const monitor = new SerialMonitor({ idleFlushMs: 0 });
  await assert.rejects(monitor.writeLine(LINE), /no está conectada/);
  await monitor.open(port);
  assert.equal(await monitor.writeLine(`  ${LINE}\n`), true);
  assert.deepEqual(port.written, [`${LINE}\r\n`]);
  assert.equal(await monitor.writeLine('   '), false);
  port.push(`clawdin>${LINE}\r\nrelay: configuración guardada\r\n`);  // el eco de la placa
  await tick();
  const text = monitor.toText({ timestamps: false });
  assert.ok(!text.includes('secreta') && !text.includes(LINE.split(' ')[1]), text);
  assert.match(text, /-- Mandado: clawdin-relay-config \(oculto\)/);
  assert.match(text, /relay: configuración guardada/);
  await monitor.close();
});

test('relay: el campo para mandar es de tipo clave y sin estilos en línea', () => {
  const html = String(renderConsolePage({ ok: true }));
  assert.match(html, /<form class="console-send" data-region="send"/);
  assert.match(html, /<input type="password" name="line"/);
  assert.ok(!/style=/.test(html), 'la CSP del Studio no deja estilos en línea');
});
