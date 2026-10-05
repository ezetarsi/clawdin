// Corre el <script> real del mockup en node, sin navegador, y ejecuta escenarios de paridad.
// - Math.random se reemplaza por mulberry32(seed) y Date por una hora fija (comando 'clock').
// - performance.now() devuelve el tiempo del escenario, así T0 = 0 igual que en el motor C++.
// - Los toques y el puntero pasan por los listeners reales del canvas (pointerdown/up/move/leave).
'use strict';
const fs = require('fs');

function mulberry32(a) {
  return function () {
    a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}

const DEFAULT_SEED = 0x2F6B3C1D; // el mismo valor por defecto que FaceEngine

function loadFactory(widgetPath) {
  const html = fs.readFileSync(widgetPath, 'utf8');
  const m = html.match(/<script>([\s\S]*)<\/script>/);
  if (!m) throw new Error('No encontré el <script> del widget en ' + widgetPath);
  const body = m[1] + '\n;return {GL,GM,frame,play,state:()=>({base,shot,baseT,shotT,sty,pokeSide}),ptr};';
  // Los parámetros tapan los globales: cada instancia tiene su propio DOM, reloj, Math y Date.
  return new Function('document', 'performance', 'requestAnimationFrame', 'console', 'Math', 'Date', body);
}

function createInstance(factory) {
  const env = { now: 0, rects: null, errors: [], clock: { h: 12, m: 0, s: 0 }, rnd: mulberry32(DEFAULT_SEED) };
  // Contexto 2D mínimo: como un canvas real, ignora valores de globalAlpha fuera de [0, 1] o NaN.
  const ctx = {
    _a: 1,
    get globalAlpha() { return this._a; },
    set globalAlpha(v) { if (typeof v === 'number' && v >= 0 && v <= 1) this._a = v; },
    fillStyle: '#000',
    fillRect(x, y, w, h) { if (env.rects) env.rects.push([x, y, w, h, this.fillStyle, this._a]); },
  };
  const listeners = {};
  const mkEl = () => ({
    style: {}, textContent: '',
    appendChild() {}, setAttribute() {},
    getContext: () => ctx,
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    // 24 px de ancho: clientX en celdas da ptr.x = clientX / 24 * 24.
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 24, height: 24 }),
  });
  const els = {};
  const document = { getElementById: id => (els[id] = els[id] || mkEl()), createElement: () => mkEl() };
  const performance = { now: () => env.now };
  const FakeMath = Object.create(Math);
  FakeMath.random = () => env.rnd();
  function FakeDate() {
    const c = env.clock;
    return { getHours: () => c.h, getMinutes: () => c.m, getSeconds: () => c.s };
  }
  const con = { error: (...a) => env.errors.push(a.map(String).join(' ')), log() {}, warn() {} };
  const api = factory(document, performance, () => {}, con, FakeMath, FakeDate);

  const dispatch = (type, x, y) => { for (const fn of listeners[type] || []) fn({ clientX: x, clientY: y }); };
  const checkPtr = (x, y) => {
    if (api.ptr.x !== x || api.ptr.y !== y) throw new Error(`coordenada de puntero no exacta: ${x},${y} -> ${api.ptr.x},${api.ptr.y}`);
  };
  return {
    env, api,
    seed(s) { env.rnd = mulberry32(s); },
    style(v) { els['st' + v].onclick(); },
    clock(h, m, s) { env.clock = { h, m, s }; },
    base(id, now) {
      env.now = now;
      const o = api.GM[id];
      if (!o || o.dur) throw new Error('base: no es un gesto persistente: ' + id);
      // play() del mockup con un gesto persistente corta el de una sola vez; setBase() del motor
      // C++ no (para eso está 'playbase'). Por eso 'base' solo va cuando no hay uno en curso.
      if (api.state().shot) throw new Error('base: hay un gesto de una sola vez en curso');
      api.play(id);
    },
    playbase(id, now) {
      // play() con un gesto persistente, aunque haya uno de una sola vez en curso.
      env.now = now;
      const o = api.GM[id];
      if (!o || o.dur) throw new Error('playbase: no es un gesto persistente: ' + id);
      api.play(id);
    },
    play(id, now) {
      env.now = now;
      const o = api.GM[id];
      if (!o || !o.dur) throw new Error('play: no es un gesto de una sola vez: ' + id);
      api.play(id);
    },
    move(x, y, now) { env.now = now; dispatch('pointermove', x, y); checkPtr(x, y); },
    leave(now) { env.now = now; dispatch('pointerleave', 0, 0); },
    tap(x, y, now) { env.now = now; dispatch('pointerdown', x, y); dispatch('pointerup', x, y); checkPtr(x, y); },
    frame(now) {
      env.now = now; env.rects = [];
      api.frame(now);
      const r = env.rects; env.rects = null;
      return r;
    },
  };
}

function hexColor(c) {
  let s = String(c).replace('#', '').toUpperCase();
  if (s.length === 3) s = s[0] + s[0] + s[1] + s[1] + s[2] + s[2];
  return s;
}

// Ejecuta los escenarios y devuelve el volcado de texto (mismo formato que parity_host.cpp).
function runScenarios(widgetPath, scenarios) {
  const factory = loadFactory(widgetPath);
  const out = [];
  const errors = [];
  for (const sc of scenarios) {
    const inst = createInstance(factory);
    out.push('S ' + sc.name);
    for (const c of sc.cmds) {
      const [op, ...a] = c;
      switch (op) {
        case 'seed': inst.seed(a[0]); break;
        case 'style': inst.style(a[0]); break;
        case 'clock': inst.clock(a[0], a[1], a[2]); break;
        case 'base': inst.base(a[0], a[1]); break;
        case 'play': inst.play(a[0], a[1]); break;
        case 'playbase': inst.playbase(a[0], a[1]); break;
        case 'move': inst.move(a[0], a[1], a[2]); break;
        case 'leave': inst.leave(a[0]); break;
        case 'tap': inst.tap(a[0], a[1], a[2]); break;
        case 'frames':
          for (let n = a[0]; n <= a[1]; n += a[2]) {
            const rects = inst.frame(n);
            out.push(`F ${n} ${rects.length}`);
            for (const [x, y, w, h, fs, al] of rects) out.push(`${x} ${y} ${w} ${h} ${hexColor(fs)} ${+(al * 255).toFixed(4)}`);
          }
          break;
        default: throw new Error('comando desconocido: ' + op);
      }
    }
    if (inst.env.errors.length) errors.push(`${sc.name}: ${inst.env.errors[0]}`);
  }
  return { text: out.join('\n') + '\n', errors };
}

function gestureList(widgetPath) {
  const inst = createInstance(loadFactory(widgetPath));
  return inst.api.GL.map(o => ({ id: o.id, c: o.c, dur: o.dur || 0, after: o.after || null, look: !!o.look }));
}

module.exports = { mulberry32, loadFactory, createInstance, runScenarios, gestureList, DEFAULT_SEED };
