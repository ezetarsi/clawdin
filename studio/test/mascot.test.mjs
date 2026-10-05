// Clawdin vivo (js/mascot.js), sin DOM: el dibujo, la escalada de cosquillas,
// los estados de la entrada, el movimiento reducido y que destroy() no deje nada.
// El botón, el documento y la ventana son de mentira, con un reloj que avanza a mano.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { CLAWD } from '../js/pixel.js';
import {
  faceFor, loginMood, lookOffset, mascotsQuiet, MOODS, mountMascot, REACTIONS, renderMascot, setMascotsQuiet, spriteParts,
  TICKLE_WINDOW_MS, tickleReaction,
} from '../js/mascot.js';

// ---------------------------------------------------------------- DOM de mentira

class FakeElement {
  constructor(doc, className = '') {
    this.ownerDocument = doc;
    this.className = className;
    this.dataset = {};
    this.children = [];
    this.parent = null;
    this.textContent = '';
    this.listeners = {};
    this.rect = { left: 100, top: 100, width: 90, height: 56 };
    const props = {};
    this.style = {
      props,
      setProperty: (name, value) => {
        props[name] = value;
      },
    };
    const classes = new Set(className.split(' ').filter(Boolean));
    this.classList = {
      add: (name) => classes.add(name),
      remove: (name) => classes.delete(name),
      contains: (name) => classes.has(name),
      toggle: (name, force = !classes.has(name)) => {
        if (force) classes.add(name);
        else classes.delete(name);
        return force;
      },
    };
  }
  get firstElementChild() {
    return this.children[0] ?? null;
  }
  append(child) {
    child.parent = this;
    this.children.push(child);
  }
  remove() {
    if (!this.parent) return;
    this.parent.children.splice(this.parent.children.indexOf(this), 1);
    this.parent = null;
  }
  replaceChildren() {
    for (const c of this.children) c.parent = null;
    this.children = [];
  }
  querySelector(selector) {
    const name = selector.replace(/^\./, '');
    for (const c of this.children) {
      if (c.className.split(' ').includes(name)) return c;
      const found = c.querySelector(selector);
      if (found) return found;
    }
    return null;
  }
  addEventListener(type, fn) {
    (this.listeners[type] ??= []).push(fn);
  }
  removeEventListener(type, fn) {
    this.listeners[type] = (this.listeners[type] ?? []).filter((f) => f !== fn);
  }
  dispatch(type, event = {}) {
    for (const fn of this.listeners[type] ?? []) fn(event);
  }
  getBoundingClientRect() {
    return this.rect;
  }
}

function fakeWorld({ reduced = false, hidden = false } = {}) {
  let now = 0;
  let nextId = 1;
  const timers = new Map();
  const frames = new Map();
  const listeners = { win: {}, doc: {}, media: [] };
  const add = (bag) => (type, fn) => (bag[type] ??= []).push(fn);
  const remove = (bag) => (type, fn) => {
    bag[type] = (bag[type] ?? []).filter((f) => f !== fn);
  };
  const media = {
    matches: reduced,
    addEventListener: (type, fn) => listeners.media.push(fn),
    removeEventListener: (type, fn) => listeners.media.splice(listeners.media.indexOf(fn), 1),
  };
  const doc = {
    visibilityState: hidden ? 'hidden' : 'visible',
    createElement: () => new FakeElement(doc),
    addEventListener: add(listeners.doc),
    removeEventListener: remove(listeners.doc),
  };
  const win = {
    setTimeout(fn, ms) {
      const id = nextId++;
      timers.set(id, { at: now + ms, fn });
      return id;
    },
    clearTimeout: (id) => timers.delete(id),
    requestAnimationFrame(fn) {
      const id = nextId++;
      frames.set(id, fn);
      return id;
    },
    cancelAnimationFrame: (id) => frames.delete(id),
    matchMedia: (query) => {
      assert.equal(query, '(prefers-reduced-motion: reduce)');
      return media;
    },
    addEventListener: add(listeners.win),
    removeEventListener: remove(listeners.win),
  };
  // El botón de renderMascot(): el SVG y la capa de burbujas.
  const el = new FakeElement(doc, 'mascot');
  const svg = new FakeElement(doc, 'mascot-svg');
  const bubbles = new FakeElement(doc, 'mascot-bubbles');
  el.append(svg);
  el.append(bubbles);
  return {
    win,
    doc,
    el,
    svg,
    bubbles,
    media,
    timers,
    frames,
    listeners,
    now: () => now,
    /** Avanza el reloj y corre los timers que vencen, en orden. */
    advance(ms) {
      const end = now + ms;
      for (;;) {
        const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at || a[0] - b[0])[0];
        if (!due) break;
        timers.delete(due[0]);
        now = due[1].at;
        due[1].fn();
      }
      now = end;
    },
    runFrames() {
      const list = [...frames.values()];
      frames.clear();
      for (const fn of list) fn();
    },
    count: (bag, type) => (listeners[bag][type] ?? []).length,
  };
}

const mount = (world, random = () => 0.5) => mountMascot(world.el, { win: world.win, now: world.now, random });
const bubbleTexts = (world) => world.bubbles.children.map((b) => b.textContent);

// ---------------------------------------------------------------- dibujo

test('dibujo: las partes juntas son el mismo Clawd del logo', () => {
  const parts = spriteParts();
  assert.deepEqual(Object.keys(parts).sort(), ['body', 'claw-l', 'claw-r', 'eye-l', 'eye-r', 'leg-0', 'leg-1', 'leg-2', 'leg-3']);
  // Se pinta en orden (cuerpo, ojos encima, pinzas, patitas) y tiene que dar el sprite tal cual.
  const grid = CLAWD.map((row) => [...'.'.repeat(row.length)]);
  for (const [name, rects] of Object.entries(parts)) {
    for (const r of rects) {
      for (let x = r.x; x < r.x + r.w; x++) {
        const ch = name.startsWith('eye') ? 'e' : '#';
        if (name === 'body' && grid[r.y][x] === 'e') continue;
        grid[r.y][x] = ch;
      }
    }
  }
  assert.deepEqual(grid.map((row) => row.join('')), CLAWD);
  assert.deepEqual(parts['claw-l'].map((r) => [r.x, r.y, r.w]), [[0, 4, 2], [0, 5, 2]], 'las pinzas son las columnas 0-1 de las filas 4-5');
  assert.deepEqual(parts['leg-3'].map((r) => [r.x, r.y]), [[12, 8], [12, 9]]);
  assert.ok(parts.body.some((r) => r.y === 2 && r.x <= 4 && r.x + r.w > 4), 'el cuerpo sigue debajo del ojo (si mira a un costado, no queda un agujero)');
});

test('dibujo: botón accesible, SVG nítido y sin estilos inline', () => {
  const out = String(renderMascot({ size: 56 }));
  assert.match(out, /^<button type="button" class="mascot" data-mascot data-mood="idle" data-face="open" aria-label="Hacele cosquillas a Clawdin">/);
  assert.match(out, /<svg class="mascot-svg" viewBox="0 0 16 10" width="89\.6" height="56" shape-rendering="crispEdges"[^>]* aria-hidden="true" focusable="false">/);
  assert.match(out, /<span class="mascot-bubbles" aria-hidden="true"><\/span><\/button>$/);
  for (const part of ['m-all', 'm-upper', 'm-body', 'm-eye-l', 'm-eye-r', 'm-claw-l', 'm-claw-r', 'm-arm-l', 'm-arm-r', 'm-leg-0', 'm-leg-3', 'm-look', 'm-z']) {
    assert.ok(out.includes(`${part}"`) || out.includes(`${part} `), `falta ${part}`);
  }
  for (const face of ['open', 'closed', 'happy', 'sad', 'dizzy']) assert.equal((out.match(new RegExp(`m-face-${face}"`, 'g')) || []).length, 2, face);
  assert.ok(!/\sstyle=/.test(out), 'sin style= (CSP)');
  assert.ok(!/<style/.test(out));
  // Medios píxeles como mucho: sigue siendo pixel art.
  for (const m of out.matchAll(/\b(?:x|y|width|height)="(-?[\d.]+)"/g)) {
    if (m[0].startsWith('width="89') || m[0].startsWith('height="56')) continue;
    assert.ok(Number.isInteger(Number(m[1]) * 2), m[0]);
  }
  assert.match(String(renderMascot({ size: 24, className: 'mascot-brand' })), /class="mascot mascot-brand"[^>]*>.*width="38\.4" height="24"/);
});

// ---------------------------------------------------------------- lógica pura

test('cosquillas: la reacción escala con los clics seguidos', () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6, 9].map((n) => [tickleReaction(n).mood, tickleReaction(n).text]), [
    ['giggle', 'ji'],
    ['giggle', 'jiji'],
    ['laugh', 'jaja'],
    ['laugh', 'jaja'],
    ['laugh', '¡jajaja!'],
    ['enough', '¡basta, me hacés cosquillas!'],
    ['enough', '¡basta, me hacés cosquillas!'],
  ]);
  assert.equal(tickleReaction(1).ms, 700);
  assert.equal(tickleReaction(3).ms, 1400);
  assert.ok(tickleReaction(6).ms > tickleReaction(3).ms);
  assert.equal(TICKLE_WINDOW_MS, 1500);
});

test('caras y miradas', () => {
  assert.equal(faceFor('idle'), 'open');
  assert.equal(faceFor('idle', true), 'closed');
  assert.equal(faceFor('sleep'), 'closed');
  for (const mood of ['giggle', 'laugh', 'happy']) assert.equal(faceFor(mood, true), 'happy', mood);
  assert.equal(faceFor('sad'), 'sad');
  assert.equal(faceFor('enough'), 'dizzy');
  assert.deepEqual(lookOffset(0, 0, 90, 56), { x: 0, y: 0 });
  assert.deepEqual(lookOffset(-60, 0, 90, 56), { x: -0.5, y: 0 });
  assert.deepEqual(lookOffset(900, -400, 90, 56), { x: 1, y: -0.5 });
  assert.deepEqual(lookOffset(-5, -5, 90, 56), { x: 0, y: 0 }, 'sin -0');
});

test('entrada: tapado con el token oculto, espía con el token visible, dormido sin servidor', () => {
  assert.equal(loginMood({ focused: true, visible: false }), 'shy');
  assert.equal(loginMood({ focused: true, visible: true }), 'peek');
  assert.equal(loginMood({ focused: false, visible: true }), 'idle');
  assert.equal(loginMood({ focused: false, offline: true }), 'sleep');
  assert.equal(loginMood({ focused: true, offline: true }), 'shy', 'si le escribís, se despierta');
  // El campo toma el foco solo al cargar: vacío no hay nada que no tenga que ver.
  assert.equal(loginMood({ focused: true, empty: true }), 'idle');
  assert.equal(loginMood({ focused: true, empty: true, visible: true }), 'idle');
  assert.equal(loginMood({ focused: true, empty: true, offline: true }), 'sleep', 'sin servidor se lo ve dormido al cargar');
  for (const mood of ['idle', 'shy', 'peek', 'sleep', 'sad', 'happy']) assert.ok(MOODS.includes(mood), mood);
});

// ---------------------------------------------------------------- controlador

test('cosquillas: escalan con clics seguidos, una burbuja por vez y vuelta sola al reposo', () => {
  const world = fakeWorld();
  const mascot = mount(world);
  assert.equal(world.el.dataset.mood, 'idle');
  assert.equal(world.el.dataset.face, 'open');
  assert.equal(world.count('win', 'pointermove'), 1);
  assert.equal(world.el.listeners.click.length, 1);

  world.el.dispatch('click');
  assert.equal(world.el.dataset.mood, 'giggle');
  assert.equal(world.el.dataset.face, 'happy');
  assert.deepEqual(bubbleTexts(world), ['ji']);
  assert.equal(world.bubbles.children[0].style.props['--bx'], '0px');
  world.advance(400);
  mascot.tickle();
  assert.deepEqual(bubbleTexts(world), ['jiji'], 'la nueva reemplaza a la anterior (si no, se tapan)');
  for (let i = 0; i < 3; i++) {
    world.advance(300);
    mascot.tickle();
  }
  assert.equal(world.el.dataset.mood, 'laugh');
  assert.deepEqual(bubbleTexts(world), ['¡jajaja!']);
  world.advance(300);
  const sixth = mascot.tickle();
  assert.equal(sixth.mood, 'enough');
  assert.equal(world.el.dataset.mood, 'enough');
  assert.equal(world.el.dataset.face, 'dizzy');
  assert.deepEqual(bubbleTexts(world), ['¡basta, me hacés cosquillas!']);

  // Se recupera solo y la burbuja se va.
  world.advance(REACTIONS.enough);
  assert.equal(world.el.dataset.mood, 'idle');
  assert.equal(world.el.dataset.face, 'open');
  assert.deepEqual(bubbleTexts(world), []);
  mascot.destroy();
});

test('cosquillas: mareado después del "¡basta!" no hace caso hasta recuperarse', () => {
  const world = fakeWorld();
  const mascot = mount(world);
  for (let i = 0; i < 6; i++) {
    world.advance(200);
    mascot.tickle();
  }
  assert.equal(world.el.dataset.mood, 'enough');
  // Seguir clickeando (cada 200 ms) no corta la vuelta ni cambia la burbuja.
  for (let t = 200; t < REACTIONS.enough; t += 200) {
    world.advance(200);
    assert.equal(mascot.tickle(), null);
    assert.equal(world.el.dataset.mood, 'enough', `a los ${t} ms`);
  }
  world.advance(200);
  assert.deepEqual(bubbleTexts(world), []);
  assert.equal(world.el.dataset.mood, 'idle');
  // Recuperado, la cuenta vuelve a empezar aunque los clics sigan seguidos.
  assert.equal(mascot.tickle().text, 'ji');
  world.advance(300);
  assert.equal(mascot.tickle().text, 'jiji');
  world.advance(TICKLE_WINDOW_MS + 1);
  assert.equal(mascot.tickle().text, 'ji', 'pasada la ventana, también');
  world.advance(REACTIONS.giggle);
  assert.equal(world.el.dataset.mood, 'idle');
  mascot.destroy();

  // Si un aviso lo interrumpe (triste, contento), también se recupera.
  const other = fakeWorld();
  const again = mount(other);
  for (let i = 0; i < 6; i++) again.tickle();
  again.setMood('sad');
  assert.equal(other.el.dataset.mood, 'sad');
  assert.equal(again.tickle().text, 'ji');
  again.destroy();
});

test('estados: un enojo o festejo pasa y vuelve al estado de fondo', () => {
  const world = fakeWorld();
  const mascot = mount(world);
  mascot.setMood('shy');
  assert.equal(world.el.dataset.mood, 'shy');
  mascot.setMood('sad');
  assert.equal(world.el.dataset.mood, 'sad');
  assert.equal(world.el.dataset.face, 'sad');
  mascot.setMood('peek');
  assert.equal(world.el.dataset.mood, 'sad', 'el fondo cambia sin cortar la reacción');
  world.advance(REACTIONS.sad);
  assert.equal(world.el.dataset.mood, 'peek');
  mascot.setMood('sleep');
  assert.equal(world.el.dataset.face, 'closed');
  mascot.setMood('happy');
  assert.equal(mascot.mood, 'happy');
  world.advance(REACTIONS.happy);
  assert.equal(mascot.mood, 'sleep');
  mascot.setMood('cualquiera');
  assert.equal(mascot.mood, 'sleep', 'un estado desconocido no hace nada');
  mascot.destroy();
});

test('reposo: parpadea (a veces doble), mira a un costado y mueve una pinza', () => {
  const world = fakeWorld();
  // random 0: parpadeo a los 3 s y doble; lo de ambiente a los 5 s y es "mirar a la izquierda".
  const mascot = mount(world, () => 0);
  assert.equal(world.timers.size, 2, 'un timer de parpadeo y uno de ambiente');
  world.advance(3000);
  assert.equal(world.el.dataset.face, 'closed');
  world.advance(140);
  assert.equal(world.el.dataset.face, 'open');
  world.advance(120);
  assert.equal(world.el.dataset.face, 'closed', 'doble parpadeo');
  world.advance(140);
  assert.equal(world.el.dataset.face, 'open');
  world.advance(5000 - 3400);
  assert.equal(world.el.style.props['--look-x'], '-1px');
  world.advance(1200);
  assert.equal(world.el.style.props['--look-x'], '0px');
  mascot.destroy();

  const world2 = fakeWorld();
  // Parpadeo a los 4,5 s (simple); a los 7,5 s, la pinza derecha.
  const picks = [0.5, 0.5, 0.6, 0.5, 0.7];
  const mascot2 = mount(world2, () => picks.shift() ?? 0.99);
  world2.advance(7500);
  assert.equal(world2.el.dataset.fidget, 'claw-r');
  world2.advance(650);
  assert.equal(world2.el.dataset.fidget, undefined);
  mascot2.destroy();
});

test('los ojos siguen al puntero con un cuadro por movimiento; el touch no cuenta', () => {
  const world = fakeWorld();
  const mascot = mount(world);
  const move = world.listeners.win.pointermove[0];
  move({ pointerType: 'touch', clientX: 900, clientY: 0 });
  assert.equal(world.frames.size, 0);
  move({ pointerType: 'mouse', clientX: 900, clientY: 0 });
  move({ pointerType: 'mouse', clientX: 950, clientY: 0 });
  assert.equal(world.frames.size, 1, 'muchos movimientos, un solo cuadro');
  world.runFrames();
  assert.equal(world.el.style.props['--look-x'], '1px');
  assert.equal(world.el.style.props['--look-y'], '-0.5px');
  world.runFrames();
  assert.equal(world.frames.size, 0, 'sin movimiento no hay trabajo');
  mascot.destroy();
});

test('pestaña oculta: se frena todo y vuelve al mostrarse', () => {
  const world = fakeWorld();
  const mascot = mount(world);
  assert.equal(world.timers.size, 2);
  world.doc.visibilityState = 'hidden';
  world.listeners.doc.visibilitychange[0]();
  assert.equal(world.timers.size, 0);
  assert.ok(world.el.classList.contains('is-paused'));
  world.listeners.win.pointermove[0]({ pointerType: 'mouse', clientX: 1, clientY: 1 });
  assert.equal(world.frames.size, 0);
  world.doc.visibilityState = 'visible';
  world.listeners.doc.visibilitychange[0]();
  assert.equal(world.timers.size, 2);
  assert.ok(!world.el.classList.contains('is-paused'));
  mascot.destroy();
});

test('movimiento reducido: sin reposo animado; las cosquillas sólo cambian la cara y dejan una burbuja quieta', () => {
  const world = fakeWorld({ reduced: true });
  const mascot = mount(world);
  assert.ok(world.el.classList.contains('is-still'));
  assert.equal(world.timers.size, 0, 'ni parpadeos ni miradas');
  world.listeners.win.pointermove[0]({ pointerType: 'mouse', clientX: 900, clientY: 0 });
  assert.equal(world.frames.size, 0, 'tampoco sigue al puntero');
  for (let i = 0; i < 6; i++) mascot.tickle();
  assert.equal(world.el.dataset.mood, 'giggle', 'nada de tumbarse');
  assert.equal(mascot.tickle(), null, 'después del "¡basta!" espera a recuperarse');
  assert.equal(world.el.dataset.face, 'happy');
  assert.deepEqual(bubbleTexts(world), ['¡basta, me hacés cosquillas!'], 'una sola burbuja');
  assert.equal(world.bubbles.children[0].style.props['--bx'], undefined, 'quieta, sin corrimiento');
  world.advance(REACTIONS.enough);
  assert.equal(world.el.dataset.mood, 'idle');
  assert.deepEqual(bubbleTexts(world), []);
  // Si el sistema vuelve a permitir movimiento, arranca el reposo.
  world.media.matches = false;
  world.listeners.media[0]({ matches: false });
  assert.ok(!world.el.classList.contains('is-still'));
  assert.equal(world.timers.size, 2);
  mascot.destroy();
});

test('"Clawdin quieto": frena a los montados y a los que vengan, como el movimiento reducido', () => {
  const world = fakeWorld();
  const mascot = mount(world);
  assert.equal(world.timers.size, 2);
  try {
    setMascotsQuiet(true);
    assert.equal(mascotsQuiet(), true);
    assert.ok(world.el.classList.contains('is-still'));
    assert.equal(world.timers.size, 0, 'ni parpadeos ni gestos');
    world.listeners.win.pointermove[0]({ pointerType: 'mouse', clientX: 900, clientY: 0 });
    assert.equal(world.frames.size, 0);
    mascot.tickle();
    assert.equal(world.el.dataset.mood, 'giggle', 'sólo la cara contenta');

    const later = fakeWorld();
    const other = mount(later);
    assert.ok(later.el.classList.contains('is-still'), 'el que se monta después también arranca quieto');
    assert.equal(later.timers.size, 0);
    other.destroy();
    setMascotsQuiet(false);
    assert.equal(later.timers.size, 0, 'desmontado ya no se entera');

    world.advance(REACTIONS.enough);
    assert.ok(!world.el.classList.contains('is-still'));
    assert.equal(world.el.dataset.mood, 'idle');
    assert.equal(world.timers.size, 2, 'vuelve el reposo');
  } finally {
    setMascotsQuiet(false);
    mascot.destroy();
  }
});

test('css: sólo mira el puntero en reposo, sin cuadros de costado en la vuelta', () => {
  const css = readFileSync(new URL('../css/studio.css', import.meta.url), 'utf8');
  assert.match(css, /\.mascot:not\(\[data-mood="idle"\]\) \.m-look \{ transform: none; \}/);
  const tumble = css.match(/@keyframes m-tumble \{[\s\S]*?\n\}/)[0];
  assert.ok(!/90deg/.test(tumble), 'de costado el sprite se sale del botón');
});

test('destroy() limpia timers, cuadros, listeners y burbujas', () => {
  const world = fakeWorld();
  const mascot = mount(world);
  mascot.tickle();
  mascot.setMood('sad');
  world.listeners.win.pointermove[0]({ pointerType: 'mouse', clientX: 1, clientY: 1 });
  assert.ok(world.timers.size > 0);
  assert.equal(world.frames.size, 1);
  mascot.destroy();
  assert.equal(world.timers.size, 0);
  assert.equal(world.frames.size, 0);
  assert.equal(world.count('win', 'pointermove'), 0);
  assert.equal(world.count('doc', 'visibilitychange'), 0);
  assert.equal(world.listeners.media.length, 0);
  assert.equal(world.el.listeners.click.length, 0);
  assert.equal(world.bubbles.children.length, 0);
  assert.equal(mascot.tickle(), null);
  mascot.setMood('happy');
  assert.equal(world.timers.size, 0, 'después de destroy no programa nada');
  mascot.destroy();
});

test('sin el botón (o sin ventana) devuelve uno que no hace nada', () => {
  const mascot = mountMascot(null);
  mascot.setMood('happy');
  assert.equal(mascot.tickle(), null);
  mascot.destroy();
});
