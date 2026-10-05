// Corre todos los tests del motor de caras:
//   1. test headless del mockup (design/mockup/test_mockup.js)
//   2. chequeo estático: el motor no usa memoria dinámica ni dependencias de plataforma
//   3. compila el motor + test_api + parity_host con zig c++ (C++17)
//   4. test de la API (test_api)
//   5. paridad cuadro por cuadro mockup JS vs motor C++ (criterio de aceptación)
// Uso: node firmware/face/test/run_tests.js [--keep-dumps]
'use strict';
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');
const { runScenarios, gestureList } = require('./mockup_runner');
const { buildScenarios, serialize } = require('./scenarios');

const FACE = path.resolve(__dirname, '..');
const ROOT = path.resolve(FACE, '..', '..');
const BUILD = path.join(ROOT, 'build', 'face');
const WIDGET = path.join(ROOT, 'design', 'mockup', 'clawd_face_v2.widget.html');
const PY = process.platform === 'win32' ? path.join(ROOT, '.venv', 'Scripts', 'python.exe') : path.join(ROOT, '.venv', 'bin', 'python');
const EXE = process.platform === 'win32' ? '.exe' : '';
const CXXFLAGS = ['-std=c++17', '-O2', '-w', '-ffp-contract=off', '-fno-exceptions', '-fno-rtti'];

const results = [];
function step(name, fn) {
  const t = Date.now();
  let ok = false, detail = '';
  try { [ok, detail] = fn(); } catch (e) { ok = false; detail = String(e && e.stack || e); }
  results.push({ name, ok, detail, ms: Date.now() - t });
  console.log(`\n[${ok ? 'OK' : 'FALLÓ'}] ${name} (${((Date.now() - t) / 1000).toFixed(1)} s)`);
  if (detail) console.log(detail.split('\n').map(l => '  ' + l).join('\n'));
  return ok;
}
function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, { encoding: 'utf8', maxBuffer: 64 << 20, ...opts });
  return { code: r.status, out: (r.stdout || '') + (r.stderr || ''), error: r.error };
}

fs.mkdirSync(BUILD, { recursive: true });

// 1. Mockup
step('mockup: test_mockup.js (sin errores, nada más allá de 10,6 celdas)', () => {
  const r = run(process.execPath, [path.join(ROOT, 'design', 'mockup', 'test_mockup.js')]);
  const lines = r.out.trim().split('\n');
  const keep = lines.filter(l => !/^[a-z_]+:\d/.test(l)); // sin la lista larga de radios
  return [r.code === 0, keep.join('\n')];
});

// 2. Chequeo estático del motor
step('motor: sin memoria dinámica ni dependencias de plataforma', () => {
  const src = fs.readFileSync(path.join(FACE, 'src', 'clawdin_face.cpp'), 'utf8') + fs.readFileSync(path.join(FACE, 'include', 'clawdin_face.h'), 'utf8');
  const code = src.replace(/\/\/.*$/gm, '').replace(/"(?:[^"\\]|\\.)*"/g, '""');
  const banned = [/\bnew\b/, /\bdelete\b/, /\bmalloc\b/, /\bcalloc\b/, /\brealloc\b/, /std::vector/, /std::string/, /std::function/, /std::map/, /#include\s*<(vector|string|functional|map|memory|iostream)>/, /esp_/, /lvgl|lv_/, /freertos/i, /printf/];
  const hits = banned.filter(re => re.test(code)).map(String);
  return [hits.length === 0, hits.length ? 'encontrado: ' + hits.join(', ') : 'ok: sin new/malloc/contenedores/printf/ESP-IDF/LVGL'];
});

// 3. Compilación
const testApiExe = path.join(BUILD, 'test_api' + EXE);
const parityExe = path.join(BUILD, 'parity_host' + EXE);
const inc = '-I' + path.join(FACE, 'include');
const engineSrc = path.join(FACE, 'src', 'clawdin_face.cpp');
const built = step('compilación con zig c++ (' + CXXFLAGS.join(' ') + ')', () => {
  const lint = run(PY, ['-m', 'ziglang', 'c++', '-std=c++17', '-O2', '-Wall', '-Wextra', '-Wpedantic', '-Wshadow', '-Wconversion', '-Werror', '-fno-exceptions', '-fno-rtti', '-ffp-contract=off', inc, '-c', engineSrc, '-o', path.join(BUILD, 'clawdin_face_lint.o')]);
  if (lint.code !== 0) return [false, 'el motor no compila limpio con -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Werror:\n' + lint.out];
  const a = run(PY, ['-m', 'ziglang', 'c++', ...CXXFLAGS, inc, engineSrc, path.join(FACE, 'test', 'test_api.cpp'), '-o', testApiExe]);
  if (a.code !== 0) return [false, 'test_api:\n' + a.out];
  const b = run(PY, ['-m', 'ziglang', 'c++', ...CXXFLAGS, inc, engineSrc, path.join(FACE, 'test', 'parity_host.cpp'), '-o', parityExe]);
  if (b.code !== 0) return [false, 'parity_host:\n' + b.out];
  return [true, 'motor sin warnings con -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Werror\n' + path.relative(ROOT, testApiExe) + '\n' + path.relative(ROOT, parityExe)];
});

// 4. Test de la API
if (built) {
  step('test_api (comportamiento de la API)', () => {
    const r = run(testApiExe, []);
    return [r.code === 0, r.out.trim()];
  });
}

// 5. Paridad
if (built) {
  step('paridad mockup JS vs motor C++', () => {
    const GL = gestureList(WIDGET);
    const scenarios = buildScenarios(GL);
    const scenFile = path.join(BUILD, 'scenarios.txt');
    const jsDump = path.join(BUILD, 'dump_js.txt');
    const cppDump = path.join(BUILD, 'dump_cpp.txt');
    fs.writeFileSync(scenFile, serialize(scenarios));
    const js = runScenarios(WIDGET, scenarios);
    fs.writeFileSync(jsDump, js.text);
    if (js.errors.length) return [false, 'el mockup tiró errores:\n' + js.errors.slice(0, 5).join('\n')];
    const r = run(parityExe, [scenFile, cppDump]);
    if (r.code !== 0) return [false, 'parity_host falló:\n' + r.out];
    const cmp = compare(js.text, fs.readFileSync(cppDump, 'utf8'));

    // Cobertura por gesto: los 80 escenarios "gesto/<id>/<estilo>" tienen que pasar.
    const perGesture = {};
    for (const g of GL) perGesture[g.id] = { ojos: null, cuerpo: null };
    for (const [name, ok] of Object.entries(cmp.scenarioOk)) {
      const m = name.match(/^gesto\/([^/]+)\/(ojos|cuerpo)$/);
      if (m && perGesture[m[1]]) perGesture[m[1]][m[2]] = ok;
    }
    const gestOk = Object.values(perGesture).filter(v => v.ojos && v.cuerpo).length;
    const badGest = Object.entries(perGesture).filter(([, v]) => !(v.ojos && v.cuerpo)).map(([k]) => k);
    const scenOk = Object.values(cmp.scenarioOk).filter(Boolean).length;
    const lines = [
      `gestos: ${gestOk}/${GL.length} pasan en los dos estilos` + (badGest.length ? ` (fallan: ${badGest.join(', ')})` : ''),
      `escenarios: ${scenOk}/${scenarios.length}`,
      `cuadros: ${cmp.frames} comparados, ${cmp.frameMismatch} distintos`,
      `rectángulos: ${cmp.rects} comparados, ${cmp.exact} idénticos, ${cmp.within} dentro de la tolerancia (±1 px, ±1/255), ${cmp.badRects} fuera`,
      `diferencia máxima: coordenadas ${cmp.maxDxy} px, tamaños ${cmp.maxDwh} px, alfa ${cmp.maxDa.toFixed(4)}/255, colores distintos ${cmp.colorDiff}`,
      `volcados: ${path.relative(ROOT, jsDump)} (${(js.text.length / 1e6).toFixed(1)} MB) y ${path.relative(ROOT, cppDump)}`,
    ];
    if (cmp.firstErrors.length) lines.push('primeras diferencias:', ...cmp.firstErrors.map(e => '  ' + e));
    const ok = cmp.structural.length === 0 && cmp.frameMismatch === 0 && gestOk === GL.length && GL.length === 40;
    if (cmp.structural.length) lines.push('errores de estructura:', ...cmp.structural.slice(0, 10).map(e => '  ' + e));
    if (ok && !process.argv.includes('--keep-dumps')) { fs.unlinkSync(jsDump); fs.unlinkSync(cppDump); lines.push('(volcados borrados; usar --keep-dumps para conservarlos)'); }
    return [ok, lines.join('\n')];
  });
}

function compare(a, b) {
  const A = a.split('\n'), B = b.split('\n');
  const st = { frames: 0, frameMismatch: 0, rects: 0, exact: 0, within: 0, badRects: 0, maxDxy: 0, maxDwh: 0, maxDa: 0, colorDiff: 0, firstErrors: [], structural: [], scenarioOk: {} };
  let i = 0, j = 0, scen = null;
  const err = msg => { if (st.firstErrors.length < 12) st.firstErrors.push(`${scen}: ${msg}`); };
  while (i < A.length && j < B.length) {
    const la = A[i], lb = B[j];
    if (la === '' && lb === '') { i++; j++; continue; }
    if (la.startsWith('S ') || lb.startsWith('S ')) {
      if (la !== lb) { st.structural.push(`escenario distinto: "${la}" vs "${lb}"`); return st; }
      scen = la.slice(2); st.scenarioOk[scen] = true; i++; j++; continue;
    }
    if (!la.startsWith('F ') || !lb.startsWith('F ')) { st.structural.push(`línea inesperada: "${la}" vs "${lb}"`); return st; }
    const [, ta, na] = la.split(' '), [, tb, nb] = lb.split(' ');
    if (ta !== tb) { st.structural.push(`${scen}: cuadro ${ta} vs ${tb}`); return st; }
    st.frames++;
    let frameBad = false;
    const nA = +na, nB = +nb;
    if (nA !== nB) { frameBad = true; err(`t=${ta}: ${nA} rectángulos en JS, ${nB} en C++`); }
    const n = Math.min(nA, nB);
    for (let k = 0; k < n; k++) {
      const ra = A[i + 1 + k].split(' '), rb = B[j + 1 + k].split(' ');
      st.rects++;
      const dxy = Math.max(Math.abs(ra[0] - rb[0]), Math.abs(ra[1] - rb[1]));
      const dwh = Math.max(Math.abs(ra[2] - rb[2]), Math.abs(ra[3] - rb[3]));
      const da = Math.abs(parseFloat(ra[5]) - parseFloat(rb[5]));
      const col = ra[4] === rb[4];
      st.maxDxy = Math.max(st.maxDxy, dxy); st.maxDwh = Math.max(st.maxDwh, dwh); st.maxDa = Math.max(st.maxDa, da);
      if (!col) st.colorDiff++;
      if (dxy === 0 && dwh === 0 && col && da <= 0.5) st.exact++;
      else if (dxy <= 1 && dwh <= 1 && col && da <= 1) st.within++;
      else { st.badRects++; frameBad = true; err(`t=${ta} rect ${k}: JS [${ra.join(' ')}] C++ [${rb.join(' ')}]`); }
    }
    if (frameBad) { st.frameMismatch++; st.scenarioOk[scen] = false; }
    i += 1 + nA; j += 1 + nB;
  }
  while (i < A.length && A[i] === '') i++;
  while (j < B.length && B[j] === '') j++;
  if (i < A.length || j < B.length) st.structural.push('los volcados tienen distinto largo');
  return st;
}

const failed = results.filter(r => !r.ok);
console.log('\n' + (failed.length ? `FALLARON ${failed.length} de ${results.length} pasos: ${failed.map(r => r.name).join('; ')}` : `OK: ${results.length} de ${results.length} pasos`));
process.exitCode = failed.length ? 1 : 0;
