// Sección Hablar, la parte de la página que no es el motor (talk.js): apretar y
// soltar con puntero, teclado y lector de pantalla (createPressControls, con
// eventos de mentira), la transcripción en el DOM (syncLog, con un DOM mínimo) y
// el modo quieto de la carita para movimiento reducido (face/preview.js en un vm).

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

import { CLICK_AFTER_PRESS_MS, createPressControls, INTERACTIVE, syncLog } from '../js/sections/hablar.js';

// ---------------------------------------------------------------- apretar y soltar

function fakeSession(status = 'ready') {
  const calls = [];
  return {
    state: { status },
    calls,
    press: () => calls.push('press'),
    release: () => calls.push('release'),
    cancelPress: () => calls.push('cancel'),
    toggle: () => calls.push('toggle'),
  };
}

/** Un elemento de mentira: `matches` dice a qué selectores de closest() responde. */
function element(matches = []) {
  const el = {
    focused: false,
    captured: null,
    closest: (selector) => (matches.includes(selector) ? el : null),
    focus() {
      this.focused = true;
    },
    setPointerCapture(id) {
      this.captured = id;
    },
  };
  return el;
}

const talkButton = element(['[data-talk]', INTERACTIVE]);
const body = element([]);
const input = element([INTERACTIVE]);

function event(init) {
  return { button: 0, detail: 1, prevented: false, preventDefault() { this.prevented = true; }, ...init };
}

function controls({ status = 'ready', dialog = false } = {}) {
  let clock = 1000;
  const session = fakeSession(status);
  const doc = { querySelector: (selector) => (dialog && selector === 'dialog[open]' ? {} : null) };
  const c = createPressControls(session, { now: () => clock, doc });
  return { c, session, tick: (ms) => { clock += ms; } };
}

test('barra espaciadora en cualquier lado: apretar, mantener (repeat) y soltar', () => {
  const { c, session } = controls();
  const down = event({ key: ' ', code: 'Space', target: body });
  c.keyDown(down);
  assert.ok(down.prevented, 'que la página no baje');
  c.keyDown(event({ key: ' ', code: 'Space', target: body, repeat: true }));
  c.keyDown(event({ key: ' ', code: 'Space', target: body }));
  assert.deepEqual(session.calls, ['press'], 'repetir la tecla no vuelve a apretar');
  c.keyUp(event({ key: 'a', target: body }));
  assert.deepEqual(session.calls, ['press'], 'soltar otra tecla no cuenta');
  const up = event({ key: ' ', code: 'Space', target: body });
  c.keyUp(up);
  assert.ok(up.prevented);
  assert.deepEqual(session.calls, ['press', 'release']);
});

test('la barra no es de Hablar en un campo, con Ctrl, con un diálogo abierto o sin charla', () => {
  for (const [options, ev] of [
    [{}, { key: ' ', target: input }],
    [{}, { key: ' ', target: body, ctrlKey: true }],
    [{ dialog: true }, { key: ' ', target: body }],
    [{ status: 'off' }, { key: ' ', target: body }],
    [{ status: 'connecting' }, { key: ' ', target: talkButton }],
    [{}, { key: 'Enter', target: body }],
  ]) {
    const { c, session } = controls(options);
    const down = event(ev);
    c.keyDown(down);
    assert.deepEqual(session.calls, [], JSON.stringify(ev.key) + JSON.stringify(options));
    assert.equal(down.prevented, false);
  }
});

test('Enter o la barra con el botón enfocado', () => {
  const { c, session } = controls({ status: 'speaking' });
  assert.equal(c.isTalkKey(event({ key: 'Enter', target: talkButton })), true);
  assert.equal(c.isTalkKey(event({ key: ' ', target: talkButton })), true);
  c.keyDown(event({ key: 'Enter', target: talkButton }));
  c.keyUp(event({ key: ' ', target: talkButton }));
  c.keyUp(event({ key: 'Enter', target: talkButton }));
  assert.deepEqual(session.calls, ['press', 'release']);
});

test('puntero: sólo el botón izquierdo sobre el botón de hablar, uno a la vez, con captura', () => {
  const { c, session } = controls();
  c.pointerDown(event({ target: body, pointerId: 1 }));
  c.pointerDown(event({ target: talkButton, pointerId: 1, button: 2 }));
  assert.deepEqual(session.calls, []);
  const down = event({ target: talkButton, pointerId: 7 });
  c.pointerDown(down);
  assert.ok(down.prevented && talkButton.focused);
  assert.equal(talkButton.captured, 7);
  c.pointerDown(event({ target: talkButton, pointerId: 8 })); // otro dedo
  c.pointerUp(event({ target: body, pointerId: 8 }));
  assert.deepEqual(session.calls, ['press']);
  c.pointerUp(event({ target: body, pointerId: 7 })); // se suelta afuera: igual vale
  assert.deepEqual(session.calls, ['press', 'release']);
  c.pointerDown(event({ target: talkButton, pointerId: 9 }));
  c.pointerCancel(event({ pointerId: 9 }));
  assert.deepEqual(session.calls, ['press', 'release', 'press', 'cancel']);
});

test('perder la ventana o la pestaña con el botón apretado termina el turno', () => {
  const { c, session } = controls();
  c.letGo();
  assert.deepEqual(session.calls, [], 'sin nada apretado no hace nada');
  c.keyDown(event({ key: ' ', target: body }));
  c.letGo();
  c.keyUp(event({ key: ' ', target: body })); // llega después: ya no cuenta
  assert.deepEqual(session.calls, ['press', 'cancel']);
  c.pointerDown(event({ target: talkButton, pointerId: 3 }));
  c.letGo();
  c.pointerUp(event({ pointerId: 3 }));
  assert.deepEqual(session.calls, ['press', 'cancel', 'press', 'cancel']);
});

test('el clic de un lector de pantalla (detail 0) abre o cierra; el que sigue a apretar, no', () => {
  const { c, session, tick } = controls();
  c.click(event({ target: talkButton, detail: 1 })); // un clic de mouse ya fue pointerdown/up
  c.click(event({ target: body, detail: 0 }));
  assert.deepEqual(session.calls, []);
  c.click(event({ target: talkButton, detail: 0 }));
  assert.deepEqual(session.calls, ['toggle']);
  // Enter en un botón dispara además un click con detail 0: es el mismo gesto.
  c.keyDown(event({ key: 'Enter', target: talkButton }));
  c.keyUp(event({ key: 'Enter', target: talkButton }));
  c.click(event({ target: talkButton, detail: 0 }));
  assert.deepEqual(session.calls, ['toggle', 'press', 'release']);
  tick(CLICK_AFTER_PRESS_MS + 1);
  c.click(event({ target: talkButton, detail: 0 }));
  assert.deepEqual(session.calls, ['toggle', 'press', 'release', 'toggle']);
});

// ---------------------------------------------------------------- la transcripción

class FakeText {
  constructor(data) {
    this.data = data;
  }

  get textContent() {
    return this.data;
  }
}

class FakeElement {
  constructor(doc, tag) {
    this.ownerDocument = doc;
    this.tagName = tag;
    this.className = '';
    this.dataset = {};
    this.childNodes = [];
    this.parent = null;
    this.scrollTop = 0;
    this.scrollHeight = 500;
  }

  get children() {
    return this.childNodes.filter((n) => n instanceof FakeElement);
  }

  get textContent() {
    return this.childNodes.map((n) => n.textContent).join('');
  }

  set textContent(value) {
    this.childNodes = [new FakeText(value)];
  }

  append(...nodes) {
    for (const node of nodes) {
      node.parent = this;
      this.childNodes.push(node);
    }
  }

  remove() {
    this.parent.childNodes = this.parent.childNodes.filter((n) => n !== this);
  }

  querySelector(selector) {
    const cls = selector.replace(/^\./, '');
    for (const child of this.children) {
      if (child.className.split(' ').includes(cls)) return child;
      const deep = child.querySelector(selector);
      if (deep) return deep;
    }
    return null;
  }
}

function fakeDocument() {
  const doc = {
    createElement: (tag) => new FakeElement(doc, tag),
    createTextNode: (data) => new FakeText(data),
  };
  return doc;
}

test('transcripción: una entrada por frase tuya, y a la de Clawdin se le suma sólo lo nuevo', () => {
  const doc = fakeDocument();
  const list = doc.createElement('ol');
  const user = { id: 1, role: 'user', text: '¿Qué hora es?' };
  const reply = { id: 2, role: 'clawdin', text: 'Son las tres.' };
  syncLog(list, [user, reply]);
  assert.equal(list.children.length, 2);
  assert.deepEqual(list.children.map((li) => li.className), ['talk-entry talk-entry-user', 'talk-entry talk-entry-clawdin']);
  assert.deepEqual(list.children.map((li) => li.querySelector('.talk-who').textContent), ['Vos', 'Clawdin']);
  assert.equal(list.scrollTop, list.scrollHeight, 'baja a lo último');
  const text = list.children[1].querySelector('.talk-text');
  const firstNode = text.childNodes[0];

  // Llega otra frase: un nodo de texto más (el lector de pantalla lee sólo ése).
  reply.text = 'Son las tres. Y diez.';
  syncLog(list, [user, reply]);
  assert.equal(text.childNodes.length, 2);
  assert.equal(text.childNodes[0], firstNode, 'lo ya leído no se toca');
  assert.equal(text.childNodes[1].data, ' Y diez.');
  assert.equal(text.textContent, 'Son las tres. Y diez.');

  // Si cambió de otra forma, se reemplaza entero; lo que se borró de la charla, se va.
  reply.text = 'Otra cosa.';
  syncLog(list, [reply]);
  assert.equal(list.children.length, 1);
  assert.equal(text.childNodes.length, 1);
  assert.equal(text.textContent, 'Otra cosa.');
  syncLog(list, []);
  assert.equal(list.children.length, 0);
});

// ---------------------------------------------------------------- la carita quieta

function loadPreview() {
  const source = readFileSync(new URL('../face/preview.js', import.meta.url), 'utf8');
  let now = 0;
  const frames = [];
  const listeners = {};
  const played = [];
  const parent = { postMessage() {} };
  const win = {
    parent,
    matchMedia: () => ({ matches: true }),
    requestAnimationFrame: (fn) => frames.push(fn),
    addEventListener: (type, fn) => {
      listeners[type] = fn;
    },
  };
  const context = vm.createContext({
    window: win,
    location: { search: '?compacto=1&gesto=reposo' },
    URLSearchParams,
    document: { documentElement: { classList: { add() {} }, setAttribute() {} } },
    performance: { now: () => now },
    GM: { reposo: {}, hablando: {}, risa: { dur: 1.5 } },
    GL: [],
    play: (id) => played.push(id),
    nb: 1234, // el próximo parpadeo (let de face.js)
    setTimeout,
    clearTimeout,
  });
  vm.runInContext(source, context);
  return {
    context,
    frames,
    played,
    at: (ms) => {
      now = ms;
    },
    // face.js pide el próximo cuadro así (requestAnimationFrame global = window).
    requestFrame: (fn) => win.requestAnimationFrame(fn),
    post: (data) => listeners.message({ source: parent, data }),
  };
}

test('carita quieta (movimiento reducido): se dibuja un ratito con cada gesto y se congela, sin parpadear', () => {
  const p = loadPreview();
  assert.deepEqual(p.played, ['reposo']);
  p.at(1000);
  p.requestFrame('a');
  assert.deepEqual(p.frames, ['a'], 'sin pedirlo, anima como siempre');

  p.post({ type: 'clawdin:still' });
  assert.equal(p.context.nb, Infinity, 'sin parpadeo: no se congela con los ojos cerrados');
  p.at(1500);
  p.requestFrame('b');
  p.at(1700);
  p.requestFrame('c');
  assert.deepEqual(p.frames, ['a', 'b'], 'después de acomodarse (600 ms) no dibuja más');

  p.at(5000);
  p.post({ type: 'clawdin:gesture', id: 'hablando' });
  assert.deepEqual(p.played, ['reposo', 'hablando']);
  assert.deepEqual(p.frames, ['a', 'b', 'c'], 'un gesto nuevo lo despierta');
  p.at(5700);
  p.requestFrame('d');
  assert.equal(p.frames.length, 3);

  // Un gesto de una vez se deja terminar (si no, quedaría trabado en ese gesto).
  p.at(6000);
  p.post({ type: 'clawdin:gesture', id: 'risa' });
  p.at(7500);
  p.requestFrame('e');
  assert.deepEqual(p.frames, ['a', 'b', 'c', 'd', 'e']);
  p.at(7700);
  p.requestFrame('f');
  assert.equal(p.frames.length, 5);

  // Cambiar el tema lo redibuja.
  p.post({ type: 'clawdin:theme', theme: 'light' });
  assert.deepEqual(p.frames.at(-1), 'f');
});
