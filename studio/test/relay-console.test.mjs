// Consola: mandar una línea a la placa (la configuración del relay de Claude
// Code, docs/relay.md) sin que sus claves queden a la vista ni en el archivo.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { renderConsolePage } from '../js/sections/console.js';
import { maskSecrets, maskSent, SerialMonitor } from '../js/serial.js';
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

test('relay: un pedazo del medio del base64 también se oculta', () => {
  const b64 = Buffer.from(JSON.stringify({ v: 1, host: 'x.emqxsl.com', port: 8883, user: 'clawdin-aparato',
    pass: 'S3cretaLarga-123', key: 'ab'.repeat(32), id: 'clawdin-a1b2c3' })).toString('base64');
  // Sin saber qué se mandó: una tira larga con mayúsculas, minúsculas y números.
  assert.equal(maskSecrets(`clawdin>${b64.slice(40, 120)}`), 'clawdin>(oculto)');
  // Sabiendo qué se mandó: hasta un pedazo corto.
  assert.equal(maskSecrets(`clawdin>${b64.slice(50, 62)}`, [b64]), 'clawdin>(oculto)');
  // Lo normal de la consola no se toca (logs, hashes en hex, palabras).
  for (const line of ['I (10) wifi: conectado', 'I (20) cpu_start: ELF file SHA256: 9a3b5c7d1e2f4a6b',
    'W (30) ClawdinRelay: Desconectado del broker (reintenta solo)', 'clawdin>clawdin-relay-estado']) {
    assert.equal(maskSecrets(line, [b64]), line);
  }
});

test('relay: el eco partido por \\r, por el redibujado o a los 300 ms no deja ver la línea', async () => {
  const port = writablePort();
  const monitor = new SerialMonitor({ idleFlushMs: 20 });
  await monitor.open(port);
  await monitor.writeLine(LINE);
  const b64 = LINE.split(' ')[1];
  // Como linenoise sin modo "dumb": \r, el prompt y una ventana del texto, varias veces.
  port.push(`\rclawdin>${b64.slice(0, 30)}\x1b[0K\rclawdin>${b64.slice(30, 70)}\x1b[0K`);
  await tick();
  await new Promise((resolve) => setTimeout(resolve, 60));  // el pedazo pendiente sale por tiempo
  port.push(`${b64.slice(70)}\r\nrelay: configuración guardada\r\n`);
  await tick();
  const text = monitor.toText({ timestamps: false });
  for (let i = 0; i + 8 <= b64.length; i += 4) {
    assert.ok(!text.includes(b64.slice(i, i + 8)), `quedó a la vista: ${b64.slice(i, i + 8)}\n${text}`);
  }
  assert.match(text, /relay: configuración guardada/);
  await monitor.close();
});

test('relay: el campo para mandar se tapa sin ser de tipo clave, y sin estilos en línea', () => {
  const html = String(renderConsolePage({ ok: true }));
  assert.match(html, /<form class="console-send" data-region="send"/);
  // type="password" haría que Chrome ofrezca (o pise) el token del Studio guardado.
  assert.match(html, /<input type="text" name="line"[^>]* autocomplete="off"/);
  assert.match(html, /<input type="text" name="line"[^>]* data-1p-ignore data-lpignore="true"/);
  assert.ok(!/type="password" name="line"/.test(html));
  const css = readFileSync(new URL('../css/studio.css', import.meta.url), 'utf8');
  assert.match(css, /\.console-send-field input\[name="line"\] \{ -webkit-text-security: disc; \}/);
  assert.ok(!/style=/.test(html), 'la CSP del Studio no deja estilos en línea');
});

test('relay: lo que se manda a mano tapa también una clave hexadecimal larga', async () => {
  const token = 'a3f9c0d2'.repeat(8); // como `openssl rand -hex 32`
  assert.equal(maskSecrets(`Mandado: ${token}`), `Mandado: ${token}`, 'lo que escribe la placa no se toca');
  assert.equal(maskSent(token), '(oculto)');
  assert.equal(maskSent('clawdin-relay-estado'), 'clawdin-relay-estado');
  const port = writablePort();
  const monitor = new SerialMonitor({ idleFlushMs: 0 });
  await monitor.open(port);
  await monitor.writeLine(token);
  await tick();
  assert.ok(!monitor.toText({ timestamps: false }).includes(token.slice(0, 16)));
  await monitor.close();
});
