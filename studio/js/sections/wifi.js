// Redes WiFi: las que Clawdin tiene guardadas, cuál usa, y agregar o borrar
// redes sin entrar al modo configuración (se aplica cuando se conecta).
//
// La contraseña viaja una sola vez al servidor, que la guarda hasta que
// Clawdin la toma y después la borra. Nunca vuelve a la página.

import { attr, html, on, patch } from '../dom.js';
import { badge, confirmDialog, errorBox, errorText, loadingBox, pageHeader } from '../ui.js';
import {
  createDeviceController,
  pendingText,
  refreshRegion,
  renderConnection,
  renderDeviceError,
  renderOldFirmware,
  watchDevice,
} from './device-common.js';

export const MAX_SAVED = 10; // SsidManager de esp-wifi-connect guarda hasta 10

/** Bytes en UTF-8 (el límite del nombre de una red es en bytes). */
export function utf8Length(text) {
  return new TextEncoder().encode(String(text ?? '')).length;
}

/** El problema del formulario, o null si se puede mandar. */
export function validateNetwork(ssid, password, limits = { ssid_bytes: 32, password_min: 8, password_max: 64 }) {
  if (!ssid) return 'Escribí el nombre de la red.';
  if (utf8Length(ssid) > limits.ssid_bytes) return `El nombre de la red es muy largo (hasta ${limits.ssid_bytes} letras).`;
  if (password === '') return null; // red abierta
  if (password.length < limits.password_min || password.length > limits.password_max) {
    return `La contraseña tiene que tener entre ${limits.password_min} y ${limits.password_max} caracteres (o dejala vacía si la red es abierta).`;
  }
  // eslint-disable-next-line no-control-regex
  if (!/^[\x20-\x7e]*$/.test(password)) return 'La contraseña no puede tener acentos ni eñes (WiFi sólo acepta esos caracteres).';
  return null;
}

/**
 * La lista para mostrar: las guardadas (de la última conexión) más lo pendiente.
 * Cada una: {ssid, inUse, saved, pending: null | {id, op}}.
 */
export function networkRows(device) {
  const rows = new Map();
  for (const ssid of device.wifi.saved ?? []) rows.set(ssid, { ssid, inUse: ssid === device.wifi.current, saved: true, pending: null });
  for (const op of device.wifi.pending) {
    const row = rows.get(op.ssid) ?? { ssid: op.ssid, inUse: op.ssid === device.wifi.current, saved: false, pending: null };
    row.pending = { id: op.id, op: op.op };
    rows.set(op.ssid, row);
  }
  return [...rows.values()];
}

function renderRow(row, state, index) {
  const headingId = `red-${index}`;
  const when = pendingText(state.device).toLowerCase();
  let status = '';
  if (row.pending?.op === 'add') status = badge(row.saved ? `Contraseña nueva · ${when}` : `Nueva · ${when}`, 'accent');
  else if (row.pending?.op === 'remove') status = badge(state.device.online ? 'Borrándose…' : 'Se borra cuando se conecte', 'error');
  return html`<div class="status-row">
    <dt id="${headingId}">${row.ssid}</dt>
    <dd>
      ${row.inUse ? badge('En uso', 'ok') : ''}${status}
      ${row.pending
        ? html`<button type="button" class="btn btn-small btn-ghost" data-action="cancel" data-id="${row.pending.id}" data-key="cancel-${row.pending.id}"
            aria-describedby="${headingId}"${attr('disabled', Boolean(state.saving))}>Cancelar</button>`
        : html`<button type="button" class="btn btn-small" data-action="remove" data-ssid="${row.ssid}" data-key="remove-${index}"
            aria-describedby="${headingId}"${attr('disabled', Boolean(state.saving))}>Borrar</button>`}
    </dd>
  </div>`;
}

export function renderNetworksCard(state) {
  const { device } = state;
  const rows = networkRows(device);
  let content;
  if (device.wifi.saved === null && !rows.length) {
    content = html`<p class="muted">Todavía no sé qué redes tiene: lo cuenta la próxima vez que se conecte.</p>`;
  } else if (!rows.length) {
    content = html`<p class="muted">No tiene redes guardadas.</p>`;
  } else {
    content = html`<dl class="status-list wifi-list">${rows.map((row, i) => renderRow(row, state, i))}</dl>`;
  }
  const savedCount = (device.wifi.saved ?? []).length;
  return html`<section class="card" aria-labelledby="redes-titulo">
    <h2 id="redes-titulo">Redes guardadas</h2>
    ${device.wifi.current ? html`<p>Ahora usa <strong>${device.wifi.current}</strong>.</p>` : ''}
    ${content}
    ${savedCount >= MAX_SAVED ? html`<p class="hint">Guarda hasta ${MAX_SAVED} redes: si agregás otra, se olvida de la más vieja.</p>` : ''}
    <p class="hint">Si borrás la red que está usando, sigue conectado hasta que se reinicie.</p>
    ${renderDeviceError(device, 'wifi')}
  </section>`;
}

export function renderAddCard(state) {
  return html`<section class="card" aria-labelledby="agregar-titulo">
    <h2 id="agregar-titulo">Agregar una red</h2>
    <form data-form="add" novalidate>
      <div class="field">
        <label for="red-nombre">Nombre de la red</label>
        <input type="text" id="red-nombre" name="ssid" autocomplete="off" spellcheck="false" autocapitalize="off" required>
      </div>
      <div class="field">
        <label for="red-clave">Contraseña</label>
        <input type="password" id="red-clave" name="password" autocomplete="new-password" spellcheck="false" autocapitalize="off" aria-describedby="red-clave-ayuda wifi-error">
        <p id="red-clave-ayuda" class="hint">Vacía si la red es abierta. Queda en el servidor sólo hasta que Clawdin la toma; después se borra.</p>
      </div>
      <p id="wifi-error" class="field-error" aria-live="assertive"></p>
      <div class="actions"><button type="submit" class="btn btn-primary" data-key="add"${attr('disabled', Boolean(state.saving))}>${state.saving === 'add' ? 'Guardando…' : 'Agregar'}</button></div>
    </form>
  </section>`;
}

export function renderWifi(state, now = Date.now()) {
  if (state.status === 'loading') return loadingBox('Preguntando qué redes conoce Clawdin…');
  if (state.status === 'error') return errorBox(state.error, { retry: 'reload', title: 'No pude traer las redes' });
  return html`<div data-region="connection-box">${renderConnection(state.device, now)}${renderOldFirmware(state.device)}</div>
    <div data-region="networks">${renderNetworksCard(state)}</div>
    <div data-region="add">${renderAddCard(state)}</div>`;
}

export function renderWifiPage() {
  return html`${pageHeader('Redes WiFi', 'Las redes que Clawdin conoce. Podés agregar o borrar sin entrar al modo configuración.')}
  <div data-region="body"></div>`;
}

export function mount(root, ctx) {
  const controller = createDeviceController(ctx.api);
  const { state } = controller;
  const doc = root.ownerDocument;
  patch(root, renderWifiPage());
  const body = root.querySelector('[data-region="body"]');
  const alive = () => !ctx.signal.aborted;
  const renderAll = () => alive() && patch(body, renderWifi(state));
  const renderNetworks = () => {
    if (!alive()) return;
    patch(body.querySelector('[data-region="connection-box"]'), html`${renderConnection(state.device)}${renderOldFirmware(state.device)}`);
    patch(body.querySelector('[data-region="networks"]'), renderNetworksCard(state));
  };
  const watcher = watchDevice(controller, {
    signal: ctx.signal,
    onChange: () => {
      if (!alive()) return;
      refreshRegion(body.querySelector('[data-region="connection-box"]'), html`${renderConnection(state.device)}${renderOldFirmware(state.device)}`);
      refreshRegion(body.querySelector('[data-region="networks"]'), renderNetworksCard(state));
    },
  });
  const change = async (what, request, okMessage) => {
    try {
      await controller.save(what, () => ctx.api.changeWifi(request));
      ctx.toast(okMessage, { kind: 'ok' });
      watcher.kick();
      return true;
    } catch (err) {
      ctx.toast(`No pude guardarlo. ${errorText(err)}`, { kind: 'error' });
      return false;
    } finally {
      renderNetworks();
    }
  };

  const offSubmit = on(root, 'submit', 'form[data-form="add"]', async (event, form) => {
    event.preventDefault();
    const ssidInput = form.querySelector('[name="ssid"]');
    const passwordInput = form.querySelector('[name="password"]');
    const errorEl = form.querySelector('#wifi-error');
    const ssid = ssidInput.value.trim();
    const password = passwordInput.value;
    const problem = validateNetwork(ssid, password, state.device.limits);
    errorEl.textContent = problem ?? '';
    for (const input of [ssidInput, passwordInput]) input.removeAttribute('aria-invalid');
    if (problem) {
      const bad = ssid && utf8Length(ssid) <= state.device.limits.ssid_bytes ? passwordInput : ssidInput;
      bad.setAttribute('aria-invalid', 'true');
      bad.focus();
      return;
    }
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    button.textContent = 'Guardando…';
    const when = state.device.online ? 'en unos segundos' : 'la próxima vez que se conecte';
    const ok = await change('add', { op: 'add', ssid, password }, `Anotada ${ssid}: Clawdin la guarda ${when}.`);
    // La contraseña no queda en la página, salió bien o mal.
    passwordInput.value = '';
    if (ok) ssidInput.value = '';
    button.disabled = false;
    button.textContent = 'Agregar';
  });

  const offClick = on(root, 'click', '[data-action]', async (event, el) => {
    const action = el.dataset.action;
    if (action === 'reload') {
      renderAll();
      await controller.load();
      renderAll();
    } else if (action === 'remove') {
      const ssid = el.dataset.ssid;
      const inUse = ssid === state.device.wifi.current;
      const ok = await confirmDialog(doc, {
        title: `¿Borrar ${ssid}?`,
        body: inUse
          ? html`<p>Es la red que está usando ahora. Sigue conectado hasta que se reinicie; después necesita otra red guardada o vas a tener que configurarlo de nuevo.</p>`
          : html`<p>Clawdin se olvida de esta red ${state.device.online ? 'en unos segundos' : 'la próxima vez que se conecte'}.</p>`,
        confirmLabel: 'Borrar',
      });
      const when = state.device.online ? 'en unos segundos' : 'la próxima vez que se conecte';
      if (ok) await change('remove', { op: 'remove', ssid }, `Listo: se olvida de ${ssid} ${when}.`);
    } else if (action === 'cancel') {
      await change('cancel', { op: 'cancel', id: Number(el.dataset.id) }, 'Cancelado.');
    }
  });

  renderAll();
  controller.load().then(() => {
    renderAll();
    watcher.schedule();
  });
  return () => {
    offSubmit();
    offClick();
  };
}
