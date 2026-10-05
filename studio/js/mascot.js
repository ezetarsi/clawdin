// Clawdin vivo: el mismo Clawd del logo (CLAWD de pixel.js), partido en
// grupos SVG que se animan por separado: cuerpo, ojos, pinzas y patitas.
//
// El JS sólo decide el estado y lo escribe en el botón (data-mood, data-face,
// data-fidget y las variables --look-x/--look-y por CSSOM); los movimientos
// son keyframes de studio.css con steps(), en píxeles enteros o medios del
// sprite, para que siga siendo pixel art. Nada de atributos style (la CSP no deja).
//
// Como dom.js, no toca `document` al importarse: los tests lo cargan en Node
// con un DOM y un reloj de mentira.

import { html, raw } from './dom.js';
import { CLAWD, pixelRects } from './pixel.js';

const BODY = 'var(--clawd, #D97757)';
const EYE = 'var(--clawd-eye, #141413)';

/** Columnas de las cuatro patitas, de izquierda a derecha. */
const LEG_COLUMNS = [3, 5, 10, 12];

/** Estados que duran hasta que alguien los cambia. */
const PERSISTENT = new Set(['idle', 'shy', 'peek', 'sleep']);

/** Reacciones: duran eso (ms) y vuelven solas al estado de fondo. */
export const REACTIONS = { happy: 900, sad: 1600, giggle: 700, laugh: 1400, enough: 2400 };

export const MOODS = [...PERSISTENT, ...Object.keys(REACTIONS)];

/** Clics seguidos a menos de esto (ms) suman cosquillas. */
export const TICKLE_WINDOW_MS = 1500;

const BUBBLE_MS = 1100;
const STILL_BUBBLE_MS = 1400;

// ---------------------------------------------------------------- dibujo

/** A qué parte del cuerpo pertenece un píxel del sprite. */
export function partOf(x, y, ch) {
  if (ch === 'e') return x < 8 ? 'eye-l' : 'eye-r';
  if (y >= 8) return `leg-${LEG_COLUMNS.indexOf(x)}`;
  if ((y === 4 || y === 5) && x < 2) return 'claw-l';
  if ((y === 4 || y === 5) && x > 13) return 'claw-r';
  return 'body';
}

/**
 * Los rectángulos de cada parte. El cuerpo incluye el lugar de los ojos
 * (pintado del color del cuerpo): así un ojo que mira a un costado no deja
 * un agujero.
 */
export function spriteParts(rows = CLAWD) {
  const masks = {};
  const put = (name, x, y, ch) => {
    masks[name] ??= rows.map((r) => '.'.repeat(r.length));
    const row = masks[name][y];
    masks[name][y] = row.slice(0, x) + ch + row.slice(x + 1);
  };
  rows.forEach((row, y) => [...row].forEach((ch, x) => {
    if (ch === '.' || ch === ' ') return;
    const part = partOf(x, y, ch);
    if (part.startsWith('eye-')) {
      put('body', x, y, '#');
      put(part, x, y, ch);
    } else put(part, x, y, ch);
  }));
  return Object.fromEntries(Object.entries(masks).map(([name, mask]) => [name, pixelRects(mask)]));
}

// Las otras caras de cada ojo, en medios píxeles desde la esquina del ojo
// (que mide 1×2): [x, y, ancho, alto]. Van para el ojo izquierdo; el derecho
// se espeja.
const EYE_SHAPES = {
  closed: [[-1, 2, 4, 1]],
  happy: [[-1, 2, 1, 1], [0, 1, 2, 1], [2, 2, 1, 1]],
  sad: [[0, 2, 2, 2], [-1, 1, 1, 1], [0, 0, 2, 1], [2, -1, 1, 1]],
  dizzy: [[-1, 0, 1, 1], [2, 0, 1, 1], [0, 1, 2, 2], [-1, 3, 1, 1], [2, 3, 1, 1]],
};

/** La "z" del que duerme, a medio píxel. */
const ZZZ = ['#####', '...#.', '..#..', '.#...', '#####'];

// Los brazos que suben las pinzas a la cara cuando se tapa los ojos (sólo se
// ven en pudor y espiando): del borde del cuerpo hasta la pinza, en escalera.
const ARMS = {
  l: [{ x: 1, y: 4, w: 2, h: 1 }, { x: 2, y: 3, w: 1, h: 1 }],
  r: [{ x: 13, y: 4, w: 2, h: 1 }, { x: 13, y: 3, w: 1, h: 1 }],
};
const SHADE = 'var(--clawd-shade, #A9583D)';

const num = (n) => String(Math.round(n * 1000) / 1000);
const rect = ({ x, y, w, h }, fill) => `<rect x="${num(x)}" y="${num(y)}" width="${num(w)}" height="${num(h)}" fill="${fill}"/>`;
const rects = (list, fill) => list.map((r) => rect(r, fill)).join('');

function eyeMarkup(name, open) {
  const ox = Math.min(...open.map((r) => r.x));
  const oy = Math.min(...open.map((r) => r.y));
  const mirror = name === 'eye-r';
  const faces = [`<g class="m-face m-face-open">${rects(open, EYE)}</g>`];
  for (const [face, shape] of Object.entries(EYE_SHAPES)) {
    const list = shape.map(([x, y, w, h]) => ({ x: ox + (mirror ? 2 - x - w : x) / 2, y: oy + y / 2, w: w / 2, h: h / 2 }));
    faces.push(`<g class="m-face m-face-${face}">${rects(list, EYE)}</g>`);
  }
  return `<g class="m-eye m-${name}"><g class="m-look">${faces.join('')}</g></g>`;
}

function spriteMarkup() {
  const parts = spriteParts();
  const legs = LEG_COLUMNS.map((_, i) => `<g class="m-leg m-leg-${i}">${rects(parts[`leg-${i}`] ?? [], BODY)}</g>`).join('');
  const claw = (side) => `<g class="m-claw m-claw-${side}"><g class="m-claw-wave">${rects(parts[`claw-${side}`] ?? [], BODY)}</g></g>`;
  const z = pixelRects(ZZZ).map((r) => ({ x: 13 + r.x / 2, y: -3 + r.y / 2, w: r.w / 2, h: r.h / 2 }));
  const arms = ['l', 'r'].map((side) => `<g class="m-arm m-arm-${side}">${rects(ARMS[side], SHADE)}</g>`).join('');
  return `<g class="m-all"><g class="m-legs">${legs}</g><g class="m-upper">`
    + `<g class="m-body">${rects(parts.body, BODY)}</g>${arms}${eyeMarkup('eye-l', parts['eye-l'])}${eyeMarkup('eye-r', parts['eye-r'])}`
    + `${claw('l')}${claw('r')}</g></g><g class="m-z">${rects(z, 'currentColor')}</g>`;
}

const SPRITE = spriteMarkup();

/**
 * El botón con Clawdin. En reposo se ve igual que clawdLogo({size}); el
 * botón le hace cosquillas (clic, tap, Enter o Espacio).
 */
export function renderMascot({ size = 56, className = '' } = {}) {
  const width = num((size * 16) / 10);
  return html`<button type="button" class="${className ? `mascot ${className}` : 'mascot'}" data-mascot data-mood="idle" data-face="open" aria-label="Hacele cosquillas a Clawdin"><svg class="mascot-svg" viewBox="0 0 16 10" width="${width}" height="${num(size)}" shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg" aria-hidden="true" focusable="false">${raw(SPRITE)}</svg><span class="mascot-bubbles" aria-hidden="true"></span></button>`;
}

// ---------------------------------------------------------------- lógica

/** Qué hace según cuántos clics seguidos lleva. */
export function tickleReaction(count) {
  if (count >= 6) return { mood: 'enough', text: '¡basta, me hacés cosquillas!', ms: REACTIONS.enough };
  if (count >= 3) return { mood: 'laugh', text: count >= 5 ? '¡jajaja!' : 'jaja', ms: REACTIONS.laugh };
  return { mood: 'giggle', text: count >= 2 ? 'jiji' : 'ji', ms: REACTIONS.giggle };
}

/** Qué ojos pone en cada estado. */
export function faceFor(mood, blinking = false) {
  if (mood === 'sleep') return 'closed';
  if (mood === 'happy' || mood === 'giggle' || mood === 'laugh') return 'happy';
  if (mood === 'sad') return 'sad';
  if (mood === 'enough') return 'dizzy';
  return blinking ? 'closed' : 'open';
}

/**
 * En la entrada: se tapa los ojos mientras escribís el token, espía si lo
 * mostrás y duerme si el servidor no contesta (salvo que lo despiertes).
 * Con el campo vacío no hay nada que no tenga que ver: aunque tenga el foco
 * (lo toma solo al cargar), sigue en reposo o dormido.
 */
export function loginMood({ focused = false, empty = false, visible = false, offline = false } = {}) {
  if (focused && !empty) return visible ? 'peek' : 'shy';
  return offline ? 'sleep' : 'idle';
}

/**
 * Para dónde mira según dónde está el puntero (distancia en px de pantalla
 * desde los ojos): hasta un píxel del sprite a los costados y medio arriba o abajo.
 */
export function lookOffset(dx, dy, width, height) {
  const ax = Math.abs(dx);
  const x = ax < width * 0.3 ? 0 : ax < width * 1.5 ? 0.5 : 1;
  const y = Math.abs(dy) < height * 0.6 ? 0 : 0.5;
  return { x: Math.sign(dx) * x || 0, y: Math.sign(dy) * y || 0 };
}

const AMBIENT = ['look-l', 'look-r', 'claw-l', 'claw-r', 'leg'];

const NOOP = { setMood() {}, tickle: () => null, destroy() {}, get mood() { return null; } };

// "Clawdin quieto" (el botón de la barra): vale para todos los Clawdin
// montados, los de ahora y los que vengan.
const live = new Set();
let quietAll = false;

/** Deja quietos (o vuelve a animar) a todos los Clawdin, como con movimiento reducido. */
export function setMascotsQuiet(quiet) {
  quietAll = Boolean(quiet);
  for (const update of live) update();
}

export const mascotsQuiet = () => quietAll;

/**
 * Le da vida al botón de renderMascot(): parpadea, respira, mira el puntero,
 * se ríe con las cosquillas. `win` trae los timers, requestAnimationFrame y
 * matchMedia (los tests pasan uno de mentira). destroy() limpia todo.
 */
export function mountMascot(el, { win = globalThis.window, random = Math.random, now = null } = {}) {
  if (!el || !win) return NOOP;
  const clock = now ?? (() => win.performance?.now?.() ?? Date.now());
  const doc = el.ownerDocument;
  const svg = el.querySelector('.mascot-svg');
  const bubbles = el.querySelector('.mascot-bubbles');
  const media = win.matchMedia?.('(prefers-reduced-motion: reduce)') ?? null;
  const idleTimers = new Set();
  const timers = new Set();
  let reduced = Boolean(media?.matches);
  let base = 'idle';
  let reaction = null;
  let endTimer = null;
  let blinking = false;
  let fidget = '';
  let glancing = false;
  let clicks = 0;
  let lastClick = -Infinity;
  let dizzy = false;
  let look = { x: 0, y: 0 };
  let pointer = null;
  let lastPointerAt = -Infinity;
  let frame = 0;
  let still = reduced || quietAll;
  let hidden = doc?.visibilityState === 'hidden';
  let destroyed = false;

  function later(fn, ms, set = timers) {
    const id = win.setTimeout(() => {
      set.delete(id);
      fn();
    }, ms);
    set.add(id);
    return id;
  }

  function clearAll(set) {
    for (const id of set) win.clearTimeout(id);
    set.clear();
  }

  const mood = () => reaction ?? base;
  const lively = () => !destroyed && !still && !hidden;

  function render({ restart = false } = {}) {
    const current = mood();
    // La misma reacción otra vez: se saca y se pone para que la animación arranque de cero.
    if (restart && el.dataset.mood === current) {
      delete el.dataset.mood;
      void el.offsetWidth;
    }
    el.dataset.mood = current;
    el.dataset.face = faceFor(current, blinking);
    if (fidget && current === 'idle') el.dataset.fidget = fidget;
    else delete el.dataset.fidget;
    el.classList.toggle('is-still', still);
    el.classList.toggle('is-paused', hidden);
  }

  function setLook(x, y) {
    if (x === look.x && y === look.y) return;
    look = { x, y };
    el.style.setProperty('--look-x', `${x}px`);
    el.style.setProperty('--look-y', `${y}px`);
  }

  // ---- reposo: parpadeos, miradas y alguna pinza o patita

  function blink(twice) {
    blinking = true;
    render();
    later(() => {
      blinking = false;
      render();
      if (twice) later(() => blink(false), 120, idleTimers);
    }, 140, idleTimers);
  }

  function scheduleBlink() {
    later(() => {
      if (!lively()) return;
      blink(random() < 0.25);
      scheduleBlink();
    }, 3000 + random() * 3000, idleTimers);
  }

  function ambient() {
    if (mood() !== 'idle') return;
    const action = AMBIENT[Math.min(AMBIENT.length - 1, Math.floor(random() * AMBIENT.length))];
    if (action.startsWith('look')) {
      // Si el puntero anda cerca, lo sigue a él y no mira para otro lado.
      if (clock() - lastPointerAt < 3000) return;
      glancing = true;
      setLook(action === 'look-l' ? -1 : 1, 0);
      later(() => {
        if (glancing) setLook(0, 0);
        glancing = false;
      }, 1200, idleTimers);
      return;
    }
    fidget = action === 'leg' ? `leg-${Math.min(3, Math.floor(random() * 4))}` : action;
    render();
    later(() => {
      fidget = '';
      render();
    }, 650, idleTimers);
  }

  function scheduleAmbient() {
    later(() => {
      if (!lively()) return;
      ambient();
      scheduleAmbient();
    }, 5000 + random() * 5000, idleTimers);
  }

  function startIdle() {
    if (!lively() || idleTimers.size) return;
    scheduleBlink();
    scheduleAmbient();
  }

  function stopIdle() {
    clearAll(idleTimers);
    blinking = false;
    fidget = '';
    if (glancing) setLook(0, 0);
    glancing = false;
    render();
  }

  // ---- reacciones

  // Después del "¡basta!" la cuenta de cosquillas vuelve a empezar.
  function recover() {
    dizzy = false;
    clicks = 0;
    lastClick = -Infinity;
  }

  function react(next, ms) {
    if (dizzy) recover();
    reaction = next;
    blinking = false;
    fidget = '';
    if (endTimer) {
      win.clearTimeout(endTimer);
      timers.delete(endTimer);
    }
    render({ restart: true });
    endTimer = later(() => {
      endTimer = null;
      reaction = null;
      if (dizzy) recover();
      render();
    }, ms);
  }

  function say(text, ms) {
    if (!bubbles || !doc) return;
    // Una burbuja por vez: la nueva reemplaza a la anterior (si no, se tapan
    // entre sí y no se lee ninguna).
    bubbles.replaceChildren();
    const bubble = doc.createElement('span');
    bubble.className = 'mascot-bubble';
    bubble.textContent = text;
    const life = still ? STILL_BUBBLE_MS : Math.max(BUBBLE_MS, ms - 200);
    bubble.style.setProperty('--life', `${life}ms`);
    if (!still) bubble.style.setProperty('--bx', `${Math.round((random() - 0.5) * 24)}px`);
    bubbles.append(bubble);
    later(() => bubble.remove(), life);
  }

  /** Devuelve la reacción, o null si no le hace nada (mareado o desmontado). */
  function tickle() {
    // Mareado después del "¡basta!": no hace caso hasta recuperarse, así se ve
    // la vuelta entera aunque sigas clickeando.
    if (destroyed || dizzy) return null;
    const t = clock();
    clicks = t - lastClick <= TICKLE_WINDOW_MS ? clicks + 1 : 1;
    lastClick = t;
    const result = tickleReaction(clicks);
    // Con movimiento reducido no hay sacudones: sólo la cara contenta.
    react(still ? 'giggle' : result.mood, result.ms);
    if (result.mood === 'enough') dizzy = true;
    say(result.text, result.ms);
    return result;
  }

  function setMood(next) {
    if (destroyed) return;
    if (PERSISTENT.has(next)) {
      base = next;
      render();
    } else if (REACTIONS[next]) react(next, REACTIONS[next]);
  }

  // ---- eventos

  const onClick = () => tickle();

  function updateLook() {
    frame = 0;
    if (!pointer || !lively() || !svg) return;
    const box = svg.getBoundingClientRect();
    if (!box.width) return;
    const { x, y } = lookOffset(pointer.x - (box.left + box.width / 2), pointer.y - (box.top + box.height * 0.3), box.width, box.height);
    setLook(x, y);
  }

  // Sólo hay trabajo cuando el puntero se mueve: un cuadro por movimiento, como mucho.
  function onPointerMove(event) {
    if (event.pointerType === 'touch' || !lively()) return;
    pointer = { x: event.clientX, y: event.clientY };
    lastPointerAt = clock();
    glancing = false;
    if (!frame) frame = win.requestAnimationFrame(updateLook);
  }

  function onVisibility() {
    hidden = doc.visibilityState === 'hidden';
    if (hidden) stopIdle();
    else {
      render();
      startIdle();
    }
  }

  // Quieto con movimiento reducido o con "Clawdin quieto".
  function updateStill() {
    const next = reduced || quietAll;
    if (destroyed || next === still) return;
    still = next;
    if (still) {
      stopIdle();
      setLook(0, 0);
    } else {
      render();
      startIdle();
    }
  }

  function onMotion(event) {
    reduced = Boolean(event.matches);
    updateStill();
  }

  const passive = { passive: true };
  el.addEventListener('click', onClick);
  win.addEventListener('pointermove', onPointerMove, passive);
  doc?.addEventListener('visibilitychange', onVisibility);
  media?.addEventListener?.('change', onMotion);
  live.add(updateStill);
  render();
  startIdle();

  return {
    setMood,
    tickle,
    get mood() {
      return destroyed ? null : mood();
    },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      clearAll(idleTimers);
      clearAll(timers);
      endTimer = null;
      if (frame) win.cancelAnimationFrame(frame);
      frame = 0;
      el.removeEventListener('click', onClick);
      win.removeEventListener('pointermove', onPointerMove, passive);
      doc?.removeEventListener('visibilitychange', onVisibility);
      media?.removeEventListener?.('change', onMotion);
      live.delete(updateStill);
      bubbles?.replaceChildren();
    },
  };
}
