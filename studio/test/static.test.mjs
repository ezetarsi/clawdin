// Controles sobre los archivos estáticos: la cara en sync con el mockup,
// scripts de terceros con versión fija, sin scripts inline en el Studio.

import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { ESPTOOL_SHA256, ESPTOOL_URL, ESPTOOL_VERSION, EWT_URL } from '../js/flasher.js';
import { buildFacePage, PAGE_PATH, SCRIPT_PATH, STUDIO_DIR, WIDGET_PATH } from '../tools/sync_face.mjs';

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name !== 'node_modules') walk(full, out);
    } else out.push(full);
  }
  return out;
}

test('la cara del Studio está en sync con design/mockup (si no: node studio/tools/sync_face.mjs)', () => {
  const { page, js } = buildFacePage(readFileSync(WIDGET_PATH, 'utf8'));
  assert.equal(readFileSync(PAGE_PATH, 'utf8').replace(/\r\n/g, '\n'), page);
  assert.equal(readFileSync(SCRIPT_PATH, 'utf8').replace(/\r\n/g, '\n'), js);
  assert.ok(!/<script>/.test(page), 'sin scripts inline');
});

test('index.html: módulo propio, sin scripts ni estilos inline', () => {
  const html = readFileSync(join(STUDIO_DIR, 'index.html'), 'utf8');
  assert.match(html, /<script type="module" src="js\/main\.js"><\/script>/);
  assert.ok(!/<script(?![^>]*\bsrc=)[^>]*>/.test(html), 'no hay <script> sin src');
  assert.ok(!/\sstyle=/.test(html), 'no hay style= (la CSP del Studio no lo permite)');
  assert.ok(!/\son[a-z]+=/.test(html), 'no hay manejadores inline');
});

test('terceros: sólo la carpeta de ESP Web Tools en unpkg, con versión fija', () => {
  const files = walk(STUDIO_DIR).filter((f) => /\.(js|html|css)$/.test(f) && !f.includes(`${join('studio', 'test')}`)
    && !f.endsWith(join('face', 'face.js')) && !f.includes(join('studio', 'vendor')));
  const urls = [];
  for (const file of files) {
    for (const m of readFileSync(file, 'utf8').matchAll(/https?:\/\/[^\s'"`)<>]+/g)) urls.push({ file, url: m[0] });
  }
  const external = urls.filter(({ url }) => !/^https?:\/\/(www\.w3\.org|127\.0\.0\.1|studio\.invalid|clawdin\.example\.com)/.test(url) && !url.includes('${'));
  for (const { file, url } of external) {
    assert.match(url, /^https:\/\/unpkg\.com\/esp-web-tools@10\.4\.0\/dist\/web\//, `${file}: ${url}`);
  }
  const flasher = readFileSync(join(STUDIO_DIR, 'js', 'flasher.js'), 'utf8');
  assert.match(flasher, /ESPTOOL_VERSION = '\d+\.\d+\.\d+'/);
  assert.match(flasher, /EWT_VERSION = '\d+\.\d+\.\d+'/);
  assert.match(flasher, /esp-web-tools@\$\{EWT_VERSION\}/);
  assert.ok(EWT_URL.startsWith('https://unpkg.com/esp-web-tools@10.4.0/dist/web/'), EWT_URL);
  // La CSP de la página (la del servidor de desarrollo; la de la API es la misma, lo
  // controla server/tests/test_studio_contract.py) deja esa carpeta y nada más de
  // afuera: ni jsdelivr ni el resto de unpkg. Se lee el texto: importarlo levantaría el servidor.
  const devServer = readFileSync(join(STUDIO_DIR, 'tools', 'dev_server.mjs'), 'utf8');
  const scriptSrc = /"script-src ([^"]+)"/.exec(devServer)[1].split(' ');
  assert.deepEqual(scriptSrc, ["'self'", 'https://unpkg.com/esp-web-tools@10.4.0/dist/web/']);
});

test('esptool-js sale de studio/vendor (mismo origen) y es el archivo revisado', () => {
  const path = fileURLToPath(ESPTOOL_URL);
  assert.ok(path.endsWith(join('studio', 'vendor', `esptool-js-${ESPTOOL_VERSION}`, 'bundle.js')), path);
  const bytes = readFileSync(path);
  assert.equal(createHash('sha256').update(bytes).digest('hex'), ESPTOOL_SHA256, 'el bundle cambió: revisalo y actualizá el SHA-256');
  assert.ok(!bytes.includes(Buffer.from('\r\n')), 'sin CRLF (git no tiene que tocarle los finales de línea)');
  const readme = readFileSync(join(STUDIO_DIR, 'vendor', 'README.md'), 'utf8');
  assert.ok(readme.includes(ESPTOOL_SHA256), 'el README de vendor/ dice el mismo SHA-256');
  const attributes = readFileSync(join(STUDIO_DIR, '..', '.gitattributes'), 'utf8');
  assert.match(attributes, /^studio\/vendor\/\*\*\/\*\.js -text$/m);
});

test('esptool-js de vendor carga y trae lo que usa el instalador', async () => {
  const lib = await import(ESPTOOL_URL);
  assert.equal(typeof lib.ESPLoader, 'function');
  assert.equal(typeof lib.Transport, 'function');
});

test('el HTML generado por JS no usa style= (CSP sin unsafe-inline)', () => {
  const files = walk(join(STUDIO_DIR, 'js'));
  for (const file of files) {
    const text = readFileSync(file, 'utf8');
    assert.ok(!/\sstyle="/.test(text), `${file} tiene style="..."`);
  }
});
