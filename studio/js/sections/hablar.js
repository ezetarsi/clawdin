// Hablar: charlar con Clawdin desde el navegador, sin la placa.
//
// Mantenés apretado el botón (o la barra espaciadora), hablás y soltás; un toque
// corto deja el micrófono abierto hasta el próximo toque. Clawdin contesta con
// su voz de robotito, la carita del mockup reacciona (escuchando, pensando,
// hablando, la emoción de la respuesta) y queda la transcripción. El audio, el
// protocolo y la cara van en talk.js; acá están la vista y el teclado.

import { attr, html, on, patch } from '../dom.js';
import { icon } from '../pixel.js';
import { createFaceDirector, createTalkSession, MAX_TYPED_TEXT, talkSupport } from '../talk.js';
import { connectFace, faceFrame, pageHeader } from '../ui.js';

const CONNECTED = new Set(['ready', 'listening', 'thinking', 'speaking']);

export function isConnected(state) {
  return CONNECTED.has(state.status);
}

/** Lo que dice la línea de estado (y anuncia el lector de pantalla). */
export function statusText(state) {
  switch (state.status) {
    case 'connecting':
      return 'Conectando con Clawdin…';
    case 'ready':
      return 'Listo. Mantené apretado el botón (o la barra espaciadora) mientras hablás.';
    case 'listening':
      return state.latched
        ? 'Te escucho. Tocá el botón (o la barra espaciadora) cuando termines.'
        : 'Te escucho. Soltá cuando termines.';
    case 'thinking':
      return 'Clawdin está pensando…';
    case 'speaking':
      return 'Clawdin está hablando. Apretá para interrumpirlo.';
    default:
      return 'Clawdin está esperando que empieces la charla.';
  }
}

export function talkButtonLabel(state) {
  if (state.status === 'listening') return state.latched ? 'Terminar de hablar' : 'Soltá para terminar';
  if (state.status === 'speaking') return 'Interrumpir y hablar';
  return 'Mantené apretado para hablar';
}

// El aviso va adentro de una región viva que ya está en la página desde el principio
// (data-region="talk-notice", aria-live): una región que aparece ya con texto no
// siempre se anuncia. Los errores la ponen en "assertive" (ver noticeLive).
export function renderNotice(notice) {
  if (!notice) return html``;
  const kind = notice.kind === 'error' ? 'error' : notice.kind === 'warn' ? 'warn' : 'ok';
  return html`<div class="notice notice-${kind} small"><p>${notice.text}</p></div>`;
}

export function noticeLive(notice) {
  return notice?.kind === 'error' ? 'assertive' : 'polite';
}

/** "10 minutos", "90 segundos"... */
function duration(seconds) {
  const s = Math.round(Number(seconds));
  if (s >= 60 && s % 60 === 0) return s === 60 ? '1 minuto' : `${s / 60} minutos`;
  return `${s} segundos`;
}

/** Los límites de la charla: los de fábrica hasta que el ticket trae los del servidor. */
export function limitsText(limits) {
  const max = limits?.max_seconds ?? 600;
  const idle = limits?.idle_seconds ?? 120;
  return `una charla a la vez, ${duration(max)} cada una y se corta sola después de ${duration(idle)} sin hablar. Cada vez que hablás, hasta 30 segundos.`;
}

export function renderControls(state, { problems = [] } = {}) {
  if (!isConnected(state)) {
    const connecting = state.status === 'connecting';
    return html`<div class="talk-start">
      <button type="button" class="btn btn-primary btn-lg" data-action="connect" data-key="talk-connect"${attr('disabled', connecting || problems.length > 0)}>
        ${connecting ? html`<span class="spinner" aria-hidden="true"></span><span>Conectando…</span>` : html`${icon('mic')}<span>Empezar a charlar</span>`}
      </button>
      <p class="hint">${problems.length ? 'Este navegador no puede: mirá el aviso de arriba.' : 'Te va a pedir permiso para usar el micrófono.'}</p>
    </div>`;
  }
  return html`<div class="talk-controls">
    <button type="button" class="talk-button" data-talk data-status="${state.status}" aria-pressed="${state.status === 'listening' ? 'true' : 'false'}"
      aria-describedby="talk-help">
      <span class="talk-button-icon">${icon('mic', { size: 32 })}</span>
      <span class="talk-button-label">${talkButtonLabel(state)}</span>
    </button>
    <p id="talk-help" class="hint">Barra espaciadora: mantenela apretada. Un toque corto deja el micrófono abierto hasta el próximo.</p>
    <div class="talk-meter-row">
      <label for="talk-meter" class="small muted">Micrófono</label>
      <meter id="talk-meter" class="talk-meter" min="0" max="1" low="0.1" high="0.85" optimum="0.5" value="${state.level.toFixed(2)}"></meter>
    </div>
    <button type="button" class="btn btn-ghost btn-small" data-action="hangup" data-key="talk-hangup">${icon('stop')}<span>Terminar charla</span></button>
  </div>`;
}

export function renderTalkPage({ problems = [] } = {}) {
  return html`${pageHeader('Hablar', 'Charlá con Clawdin desde la compu, sin la placa: mantené apretado el botón (o la barra espaciadora), hablá y soltá. Te contesta con su voz de robotito.')}
  ${problems.length ? html`<div class="notice notice-error" role="alert"><p><strong>Así no se puede hablar.</strong></p><ul>${problems.map((p) => html`<li>${p.message}</li>`)}</ul></div>` : ''}
  <div class="talk-layout">
    <section class="card talk-stage" aria-labelledby="talk-stage-title">
      <h2 id="talk-stage-title" class="sr-only">Clawdin</h2>
      ${faceFrame({ gesture: 'reposo', title: 'Cara de Clawdin: reacciona a la charla', className: 'face-frame talk-face' })}
      <p class="talk-status" role="status" aria-live="polite" data-region="talk-status">${statusText({ status: 'off' })}</p>
      <div data-region="talk-notice" aria-live="polite" aria-atomic="true"></div>
      <div data-region="talk-controls"></div>
    </section>
    <section class="card talk-chat" aria-labelledby="talk-log-title">
      <div class="talk-chat-head">
        <h2 id="talk-log-title">Charla</h2>
        <button type="button" class="btn btn-ghost btn-small" data-action="clear" data-key="talk-clear">Borrar</button>
      </div>
      <p class="talk-empty muted" data-region="talk-empty">Todavía no hablaron. Lo que digas y lo que conteste Clawdin aparece acá.</p>
      <ol class="talk-log" role="log" aria-live="polite" aria-labelledby="talk-log-title" data-region="talk-log"></ol>
      <form class="talk-type" data-action="type" novalidate>
        <label for="talk-text">O escribile</label>
        <div class="input-row">
          <input id="talk-text" name="text" type="text" maxlength="${MAX_TYPED_TEXT}" autocomplete="off" spellcheck="true" disabled
            placeholder="¿Qué hora es en Japón?">
          <button type="submit" class="btn" data-key="talk-send" disabled>Mandar</button>
        </div>
      </form>
    </section>
  </div>
  <details class="card talk-about">
    <summary>Qué necesita, límites y qué pasa con lo que decís</summary>
    <ul>
      <li><strong>Necesita</strong> Chrome o Edge, un micrófono y el servidor de voz andando con sus claves: Groq (u OpenAI) para entenderte y Anthropic para contestar.</li>
      <li><strong>Límites:</strong> <span data-region="talk-limits">${limitsText(null)}</span></li>
      <li><strong>Privacidad:</strong> el micrófono queda abierto mientras dura la charla, pero el audio sale de la compu sólo mientras apretás el botón. Pasa por el Studio y el servidor de voz sin guardarse; Groq (u OpenAI) recibe el audio de cada frase, Anthropic el texto de la charla y Microsoft el de cada respuesta. El log del servidor de voz guarda lo que entendió.</li>
      <li>Desde acá Clawdin no maneja el aparato: el volumen, el brillo o el pomodoro son de la placa.</li>
    </ul>
  </details>`;
}

/**
 * La transcripción en el DOM, entrada por entrada: así el lector de pantalla anuncia
 * sólo lo nuevo. Cuando una respuesta de Clawdin suma una frase, se agrega sólo esa
 * frase (un nodo de texto más), sin reemplazar lo que ya se leyó.
 */
export function syncLog(list, transcript) {
  const doc = list.ownerDocument;
  const ids = new Set(transcript.map((entry) => String(entry.id)));
  for (const li of [...list.children]) if (!ids.has(li.dataset.id)) li.remove();
  const existing = new Map([...list.children].map((li) => [li.dataset.id, li]));
  for (const entry of transcript) {
    let li = existing.get(String(entry.id));
    if (!li) {
      li = doc.createElement('li');
      li.dataset.id = String(entry.id);
      li.className = `talk-entry talk-entry-${entry.role === 'user' ? 'user' : 'clawdin'}`;
      const who = doc.createElement('span');
      who.className = 'talk-who';
      who.textContent = entry.role === 'user' ? 'Vos' : 'Clawdin';
      const text = doc.createElement('p');
      text.className = 'talk-text';
      li.append(who, text);
      list.append(li);
    }
    const text = li.querySelector('.talk-text');
    const shown = text.textContent;
    if (shown === entry.text) continue;
    if (shown && entry.text.startsWith(shown)) text.append(doc.createTextNode(entry.text.slice(shown.length)));
    else text.textContent = entry.text;
  }
  list.scrollTop = list.scrollHeight;
}

/** Lo que talk.js necesita del navegador. */
export function browserEnv(win) {
  return {
    WebSocket: win.WebSocket,
    AudioEncoder: win.AudioEncoder,
    AudioDecoder: win.AudioDecoder,
    AudioData: win.AudioData,
    EncodedAudioChunk: win.EncodedAudioChunk,
    AudioContext: win.AudioContext,
    AudioWorkletNode: win.AudioWorkletNode,
    mediaDevices: win.navigator?.mediaDevices,
    location: win.location,
    isSecureContext: win.isSecureContext,
    setTimeout: win.setTimeout.bind(win),
    clearTimeout: win.clearTimeout.bind(win),
    now: () => win.performance.now(),
  };
}

// Donde la barra espaciadora es de otro control (escribir, otro botón, un link).
export const INTERACTIVE = 'input, textarea, select, button, a[href], summary, iframe, [contenteditable=""], [contenteditable="true"], [role="button"], [role="link"]';
// Un clic que llega hasta esto después de apretar o soltar es el mismo gesto, no un toque aparte.
export const CLICK_AFTER_PRESS_MS = 600;

/**
 * Apretar y soltar: puntero, barra espaciadora (en cualquier lado que no sea otro
 * control), Enter con el botón enfocado y el clic de un lector de pantalla. No toca
 * el DOM por su cuenta (recibe los eventos y `doc` para ver si hay un diálogo
 * abierto), así se prueba en Node con eventos de mentira.
 */
export function createPressControls(session, { now, doc }) {
  let pointerId = null;
  let heldKey = null;
  let lastDirect = 0;

  function isTalkKey(event) {
    if (event.ctrlKey || event.metaKey || event.altKey) return false;
    const space = event.key === ' ' || event.code === 'Space';
    const onButton = Boolean(event.target?.closest?.('[data-talk]'));
    if (onButton) return space || event.key === 'Enter';
    // La barra espaciadora vale en cualquier lado de la página que no sea otro control.
    return space && !event.target?.closest?.(INTERACTIVE) && !doc?.querySelector?.('dialog[open]');
  }

  /** Se perdió el botón (la ventana perdió el foco, la pestaña se ocultó): si estaba apretado, termina. */
  function letGo() {
    if (pointerId !== null || heldKey) {
      pointerId = null;
      heldKey = null;
      session.cancelPress();
    }
  }

  return {
    isTalkKey,
    letGo,
    pointerDown(event) {
      const button = event.target?.closest?.('[data-talk]');
      if (!button || event.button !== 0 || pointerId !== null) return;
      event.preventDefault(); // en el celular, que no seleccione texto ni abra el menú
      button.focus?.({ preventScroll: true });
      try {
        button.setPointerCapture?.(event.pointerId);
      } catch {
        // sin captura: igual llega el pointerup al documento
      }
      pointerId = event.pointerId;
      lastDirect = now();
      session.press();
    },
    pointerUp(event) {
      if (pointerId === null || event.pointerId !== pointerId) return;
      pointerId = null;
      lastDirect = now();
      session.release();
    },
    pointerCancel(event) {
      if (pointerId === null || event.pointerId !== pointerId) return;
      pointerId = null;
      session.cancelPress();
    },
    keyDown(event) {
      if (!isConnected(session.state) || !isTalkKey(event)) return;
      event.preventDefault();
      if (event.repeat || heldKey) return;
      heldKey = event.key;
      lastDirect = now();
      session.press();
    },
    keyUp(event) {
      if (!heldKey || event.key !== heldKey) return;
      event.preventDefault();
      heldKey = null;
      lastDirect = now();
      session.release();
    },
    // Un "clic" sin puntero ni teclado (lectores de pantalla en modo exploración): abre o cierra el micrófono.
    click(event) {
      if (!event.target?.closest?.('[data-talk]') || event.detail !== 0) return;
      if (now() - lastDirect < CLICK_AFTER_PRESS_MS) return;
      session.toggle();
    },
  };
}

export function mount(root, ctx, { env = null } = {}) {
  const doc = root.ownerDocument;
  const win = doc.defaultView;
  const talkEnv = env ?? browserEnv(win);
  const problems = talkSupport(talkEnv);
  patch(root, renderTalkPage({ problems }));

  const statusEl = root.querySelector('[data-region="talk-status"]');
  const noticeEl = root.querySelector('[data-region="talk-notice"]');
  const controlsEl = root.querySelector('[data-region="talk-controls"]');
  const logEl = root.querySelector('[data-region="talk-log"]');
  const emptyEl = root.querySelector('[data-region="talk-empty"]');
  const limitsEl = root.querySelector('[data-region="talk-limits"]');
  const textInput = root.querySelector('#talk-text');
  const sendButton = root.querySelector('.talk-type [type="submit"]');
  const reducedMotion = Boolean(win.matchMedia?.('(prefers-reduced-motion: reduce)').matches);

  const face = connectFace(root.querySelector('iframe.face-frame'), win);
  // Con movimiento reducido la carita queda quieta entre gesto y gesto (studio/face/preview.js).
  if (reducedMotion) face.still();
  const director = createFaceDirector(face, { setTimeout: talkEnv.setTimeout, clearTimeout: talkEnv.clearTimeout, reducedMotion });
  let renderedKey = null; // 'off', 'connecting' o 'on' (con charla)

  const talkButton = () => controlsEl.querySelector('[data-talk]');

  function renderControlsIfNeeded(state) {
    const connected = isConnected(state);
    const key = connected ? 'on' : state.status;
    if (key === renderedKey) {
      // Mientras hay charla, el botón no se rearma (lo podés estar apretando): se le cambian los atributos.
      const button = talkButton();
      if (button) {
        button.dataset.status = state.status;
        button.setAttribute('aria-pressed', state.status === 'listening' ? 'true' : 'false');
        button.querySelector('.talk-button-label').textContent = talkButtonLabel(state);
      }
      return;
    }
    const hadFocus = controlsEl.contains(doc.activeElement);
    renderedKey = key;
    patch(controlsEl, renderControls(state, { problems }));
    textInput.disabled = !connected;
    sendButton.disabled = !connected;
    if (hadFocus || connected) (talkButton() ?? controlsEl.querySelector('[data-action="connect"]'))?.focus({ preventScroll: true });
  }

  const session = createTalkSession({
    api: ctx.api,
    env: talkEnv,
    onChange(state, what) {
      if (ctx.signal.aborted) return;
      if (what === 'status' || what === 'latched') {
        statusEl.textContent = statusText(state);
        renderControlsIfNeeded(state);
        const meter = controlsEl.querySelector('#talk-meter');
        if (meter) meter.value = state.level; // al dejar de escuchar vuelve a cero
        if (what === 'status') director.status(state.status);
        if (what === 'status' && state.status === 'ready' && state.limits && limitsEl) limitsEl.textContent = limitsText(state.limits);
      } else if (what === 'level') {
        const meter = controlsEl.querySelector('#talk-meter');
        if (meter) meter.value = state.level;
      } else if (what === 'emotion') {
        if (state.emotion) director.emotion(state.emotion);
      } else if (what === 'notice') {
        noticeEl.setAttribute('aria-live', noticeLive(state.notice));
        patch(noticeEl, renderNotice(state.notice));
      } else if (what === 'transcript') {
        syncLog(logEl, state.transcript);
        emptyEl.hidden = state.transcript.length > 0;
      } else if (what === 'no-answer') {
        director.oneShot('no_entendi');
      }
    },
  });
  renderControlsIfNeeded(session.state);

  // ---------------------------------------------------------------- apretar y soltar
  const controls = createPressControls(session, { now: talkEnv.now, doc });
  const onVisibility = () => {
    if (doc.visibilityState === 'hidden') controls.letGo();
  };
  const listeners = [
    [root, 'pointerdown', controls.pointerDown],
    [doc, 'pointerup', controls.pointerUp],
    [doc, 'pointercancel', controls.pointerCancel],
    [doc, 'keydown', controls.keyDown],
    [doc, 'keyup', controls.keyUp],
    [doc, 'visibilitychange', onVisibility],
    [win, 'blur', controls.letGo],
  ];

  const offs = [
    on(root, 'click', '[data-action="connect"]', () => session.connect()),
    on(root, 'click', '[data-action="hangup"]', () => session.disconnect()),
    on(root, 'click', '[data-action="clear"]', () => session.clearTranscript()),
    on(root, 'click', '[data-talk]', controls.click),
    on(root, 'contextmenu', '[data-talk]', (event) => event.preventDefault()),
    on(root, 'submit', 'form[data-action="type"]', (event) => {
      event.preventDefault();
      if (session.sendText(textInput.value)) textInput.value = '';
    }),
  ];
  for (const [target, type, fn] of listeners) target.addEventListener(type, fn);

  return () => {
    offs.forEach((off) => off());
    for (const [target, type, fn] of listeners) target.removeEventListener(type, fn);
    session.destroy();
    director.destroy();
    face.destroy();
  };
}
