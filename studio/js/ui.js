// Piezas de interfaz compartidas: avisos, diálogo de confirmación, cajas de
// estado y la carita del mockup en un iframe.

import { ApiError } from './api.js';
import { html } from './dom.js';
import { icon } from './pixel.js';

export function errorText(err) {
  if (err instanceof ApiError) {
    return err.detail && err.detail !== err.message ? `${err.message} (${err.detail})` : err.message;
  }
  return err?.message || String(err ?? 'Error desconocido');
}

export function pageHeader(title, lead = '') {
  return html`<header class="page-head">
    <h1 tabindex="-1">${title}</h1>
    ${lead ? html`<p class="lead">${lead}</p>` : ''}
  </header>`;
}

export function loadingBox(text = 'Cargando…') {
  return html`<p class="loading" role="status"><span class="spinner" aria-hidden="true"></span>${text}</p>`;
}

export function errorBox(err, { retry = null, title = 'Algo salió mal' } = {}) {
  return html`<div class="notice notice-error" role="alert">
    <p><strong>${title}.</strong> ${errorText(err)}</p>
    ${retry ? html`<button type="button" class="btn" data-action="${retry}" data-key="${retry}">Probar de nuevo</button>` : ''}
  </div>`;
}

export function badge(text, kind = 'muted') {
  return html`<span class="badge badge-${kind}">${text}</span>`;
}

// ---------------------------------------------------------------- avisos

export function createToaster(region) {
  return {
    show(message, { kind = 'info', timeout = kind === 'error' ? 9000 : 5000 } = {}) {
      const el = region.ownerDocument.createElement('div');
      el.className = `toast toast-${kind}`;
      el.setAttribute('role', kind === 'error' ? 'alert' : 'status');
      const text = region.ownerDocument.createElement('p');
      text.textContent = message;
      const close = region.ownerDocument.createElement('button');
      close.type = 'button';
      close.className = 'toast-close';
      close.setAttribute('aria-label', 'Cerrar aviso');
      close.textContent = '×';
      close.addEventListener('click', () => el.remove());
      el.append(text, close);
      region.append(el);
      if (timeout) setTimeout(() => el.remove(), timeout);
      return el;
    },
  };
}

// ---------------------------------------------------------------- confirmación

/**
 * Diálogo modal nativo (<dialog>): maneja el foco y Escape solo.
 * Devuelve una promesa con true si se confirmó.
 */
export function confirmDialog(doc, { title, body, confirmLabel = 'Confirmar', cancelLabel = 'Cancelar' }) {
  return new Promise((resolve) => {
    const dialog = doc.createElement('dialog');
    dialog.className = 'dialog';
    dialog.setAttribute('aria-labelledby', 'dialog-title');
    dialog.innerHTML = String(html`<form method="dialog">
      <h2 id="dialog-title">${title}</h2>
      <div class="dialog-body">${body}</div>
      <div class="actions actions-end">
        <button class="btn" value="cancel" type="submit">${cancelLabel}</button>
        <button class="btn btn-primary" value="ok" type="submit">${confirmLabel}</button>
      </div>
    </form>`);
    // La respuesta sale del submit o del Escape (eventos inmediatos); "close" se
    // encola como tarea y en una pestaña frenada puede tardar, así que queda de respaldo.
    let settled = false;
    const finish = (ok) => {
      if (settled) return;
      settled = true;
      resolve(ok);
      setTimeout(() => dialog.remove(), 0);
    };
    dialog.querySelector('form').addEventListener('submit', (event) => finish(event.submitter?.value === 'ok'));
    dialog.addEventListener('cancel', () => finish(false));
    dialog.addEventListener('close', () => finish(dialog.returnValue === 'ok'));
    doc.body.append(dialog);
    dialog.showModal();
    dialog.querySelector('button[value="ok"]').focus();
  });
}

// ---------------------------------------------------------------- carita

/**
 * iframe con el mockup de la cara (face/index.html). Va con sandbox: sólo
 * puede correr sus scripts, y se le habla por postMessage.
 */
export function faceFrame({
  gesture = null,
  compact = true,
  title = 'Cara de Clawdin animada',
  className = 'face-frame',
  theme = globalThis.document?.documentElement?.dataset?.theme ?? 'dark',
} = {}) {
  const params = new URLSearchParams();
  if (compact) params.set('compacto', '1');
  if (gesture) params.set('gesto', gesture);
  if (theme === 'light') params.set('tema', 'claro');
  return html`<iframe class="${className}" src="face/index.html?${params.toString()}" title="${title}" sandbox="allow-scripts" loading="lazy" referrerpolicy="no-referrer"></iframe>`;
}

/** Avisa a todas las caritas de la página que cambió el tema. */
export function broadcastFaceTheme(doc, theme) {
  for (const frame of doc.querySelectorAll('iframe.face-frame')) {
    frame.contentWindow?.postMessage({ type: 'clawdin:theme', theme }, '*');
  }
}

/** Control de un iframe de la cara: setGesture(id), cycle(), onReady(fn), destroy(). */
export function connectFace(iframe, win = globalThis.window) {
  let ready = false;
  let gestures = [];
  const queue = [];
  const readyListeners = [];
  const send = (message) => {
    if (ready && iframe.contentWindow) iframe.contentWindow.postMessage(message, '*');
    else queue.push(message);
  };
  const onMessage = (event) => {
    if (event.source !== iframe.contentWindow) return;
    const data = event.data;
    if (data?.type !== 'clawdin:ready') return;
    ready = true;
    gestures = Array.isArray(data.gestures)
      ? data.gestures.filter((g) => typeof g?.id === 'string').map((g) => ({ id: g.id, label: String(g.label ?? g.id), category: String(g.category ?? '') }))
      : [];
    for (const message of queue.splice(0)) iframe.contentWindow.postMessage(message, '*');
    for (const fn of readyListeners) fn(gestures);
  };
  win.addEventListener('message', onMessage);
  return {
    setGesture: (id) => send({ type: 'clawdin:gesture', id }),
    cycle: () => send({ type: 'clawdin:cycle' }),
    /** Quieta entre gesto y gesto, para movimiento reducido (ver face/preview.js). */
    still: () => send({ type: 'clawdin:still' }),
    onReady(fn) {
      if (ready) fn(gestures);
      else readyListeners.push(fn);
    },
    destroy: () => win.removeEventListener('message', onMessage),
  };
}

export { icon };
