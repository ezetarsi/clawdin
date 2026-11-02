// Dispositivo: lo que contó Clawdin la última vez que se conectó, brillo y
// volumen, su nombre en el Studio y reiniciarlo (se aplica cuando se conecta).

import { attr, html, on, patch } from '../dom.js';
import { formatDate } from '../format.js';
import { badge, confirmDialog, errorBox, errorText, loadingBox, pageHeader } from '../ui.js';
import {
  createDeviceController,
  formatUtcOffset,
  pendingBadge,
  pendingText,
  refreshRegion,
  renderConnection,
  renderDeviceError,
  renderOldFirmware,
  savedMessage,
  timeAgo,
  watchDevice,
} from './device-common.js';

export const DEFAULT_NAME = 'Clawdin';
const SIGNALS = { strong: 'buena señal', medium: 'señal regular', weak: 'señal débil' };

export function batteryText(battery) {
  if (!battery) return null;
  return `${battery.level} %${battery.charging ? ', cargando' : ''}`;
}

export function renderStatusCard(state, now = Date.now()) {
  const { device } = state;
  const name = state.settings.device_name || DEFAULT_NAME;
  const unknown = html`<span class="muted">Todavía no lo sé</span>`;
  const row = (label, value) => html`<div class="status-row"><dt>${label}</dt><dd>${value ?? unknown}</dd></div>`;
  const reported = device.reported ?? {};
  const percent = (value) => (value == null ? null : `${value} %`);
  const wifi = device.wifi.current
    ? html`${device.wifi.current}${device.wifi.signal && SIGNALS[device.wifi.signal] ? html` <span class="muted">(${SIGNALS[device.wifi.signal]})</span>` : ''}`
    : null;
  const zone = device.timezone_offset != null
    ? html`${formatUtcOffset(device.timezone_offset)} <span class="muted">(la del servidor)</span>`
    : null;
  return html`<section class="card" aria-labelledby="estado-titulo">
    <h2 id="estado-titulo">${name}</h2>
    <dl class="status-list">
      ${row('Se conectó', device.last_seen ? html`${timeAgo(device.last_seen, now)} <span class="muted">(${formatDate(device.last_seen)})</span>` : html`<span class="muted">Nunca, todavía</span>`)}
      ${row('Firmware', device.firmware_version)}
      ${row('Batería', batteryText(device.battery))}
      ${row('Volumen', percent(reported.volume))}
      ${row('Brillo', percent(reported.brightness))}
      ${row('WiFi', wifi)}
      ${row('Zona horaria', zone)}
    </dl>
    <p class="hint">${device.device_id ? html`Aparato <code>${device.device_id}</code>. ` : ''}Son los datos de la última vez que se conectó.
      La hora la toma del servidor al encender: se cambia en su config (<code>server.timezone_offset</code>), no desde acá.</p>
  </section>`;
}

function slider(id, name, label, value) {
  return html`<div class="field">
    <label for="${id}">${label}: <output for="${id}" data-output="${name}">${value} %</output></label>
    <input type="range" id="${id}" name="${name}" min="0" max="100" step="5" value="${value}">
  </div>`;
}

// Lo que muestran los controles cuando no se sabe nada (los valores de fábrica de xiaozhi).
export const DEFAULT_LEVELS = { volume: 70, brightness: 75 };

/**
 * Sólo lo que se movió: si mandara los dos, un volumen que cambiaste hablándole
 * ("subí el volumen") volvería al del Studio en la próxima conexión.
 */
export function changedLevels(device, data) {
  const changes = {};
  for (const key of ['volume', 'brightness']) {
    const value = Number(data.get(key));
    const shown = device.settings[key] ?? DEFAULT_LEVELS[key];
    if (Number.isFinite(value) && value !== shown) changes[key] = value;
  }
  return changes;
}

export function renderLevelsCard(state) {
  const { device } = state;
  const volume = device.settings.volume ?? DEFAULT_LEVELS.volume;
  const brightness = device.settings.brightness ?? DEFAULT_LEVELS.brightness;
  return html`<section class="card" aria-labelledby="niveles-titulo">
    <h2 id="niveles-titulo">Brillo y volumen ${pendingBadge(device, 'volume') || pendingBadge(device, 'brightness')}</h2>
    <form data-form="levels">
      ${slider('volumen', 'volume', 'Volumen', volume)}
      ${slider('brillo', 'brightness', 'Brillo', brightness)}
      <p class="hint">De noche y cuando duerme, Clawdin baja el brillo solo; esto es el brillo de día.</p>
      <div class="actions"><button type="submit" class="btn btn-primary" data-key="save-levels"${attr('disabled', Boolean(state.saving))}>${state.saving === 'save-levels' ? 'Guardando…' : 'Guardar'}</button></div>
    </form>
    ${renderDeviceError(device, 'volume')}${renderDeviceError(device, 'brightness')}
  </section>`;
}

export function renderNameCard(state) {
  const name = state.settings.device_name || DEFAULT_NAME;
  return html`<section class="card" aria-labelledby="nombre-titulo">
    <h2 id="nombre-titulo">Nombre</h2>
    <form data-form="name">
      <div class="field">
        <label for="nombre">Cómo se llama este aparato</label>
        <input type="text" id="nombre" name="device_name" maxlength="40" value="${name}" autocomplete="off" aria-describedby="nombre-ayuda">
        <p id="nombre-ayuda" class="hint">Es el nombre con el que lo ves acá, en el Studio. Él se sigue presentando como Clawdin.</p>
      </div>
      <div class="actions"><button type="submit" class="btn btn-primary" data-key="save-name"${attr('disabled', Boolean(state.saving))}>${state.saving === 'save-name' ? 'Guardando…' : 'Guardar'}</button></div>
    </form>
  </section>`;
}

export function renderRebootCard(state) {
  const pending = state.device.pending.includes('reboot');
  return html`<section class="card" aria-labelledby="reiniciar-titulo">
    <h2 id="reiniciar-titulo">Reiniciar ${pending ? badge(pendingText(state.device), 'accent') : ''}</h2>
    ${pending
      ? html`<p>${state.device.online
        ? 'Clawdin se reinicia en unos segundos, después de aplicar los otros cambios.'
        : 'Clawdin se va a reiniciar la próxima vez que se conecte, después de aplicar los otros cambios.'}</p>
        <div class="actions"><button type="button" class="btn" data-action="cancel-reboot" data-key="cancel-reboot"${attr('disabled', Boolean(state.saving))}>No reiniciar</button></div>`
      : html`<p>Sirve si quedó trabado o para que tome una red WiFi nueva. Tarda unos segundos y vuelve solo.</p>
        <div class="actions"><button type="button" class="btn" data-action="reboot" data-key="reboot"${attr('disabled', Boolean(state.saving))}>Reiniciar a Clawdin</button></div>`}
  </section>`;
}

export function renderDevice(state, now = Date.now()) {
  if (state.status === 'loading') return loadingBox('Preguntando cómo está Clawdin…');
  if (state.status === 'error') return errorBox(state.error, { retry: 'reload', title: 'No pude traer el estado del aparato' });
  return html`<div data-region="connection-box">${renderConnection(state.device, now)}${renderOldFirmware(state.device)}</div>
    <div data-region="status">${renderStatusCard(state, now)}</div>
    <div data-region="levels">${renderLevelsCard(state)}</div>
    <div data-region="name">${renderNameCard(state)}</div>
    <div data-region="reboot">${renderRebootCard(state)}</div>`;
}

export function renderDevicePage() {
  return html`${pageHeader('Dispositivo', 'Los ajustes de la placa, sin tener que hablarle.')}
  <div data-region="body"></div>`;
}

export function mount(root, ctx) {
  const controller = createDeviceController(ctx.api, { withSettings: true });
  const { state } = controller;
  const doc = root.ownerDocument;
  patch(root, renderDevicePage());
  const body = root.querySelector('[data-region="body"]');
  const alive = () => !ctx.signal.aborted;
  const renderAll = () => alive() && patch(body, renderDevice(state));
  const CARDS = { levels: renderLevelsCard, name: renderNameCard, reboot: renderRebootCard };
  const renderCards = (...names) => {
    if (!alive()) return;
    patch(body.querySelector('[data-region="connection-box"]'), html`${renderConnection(state.device)}${renderOldFirmware(state.device)}`);
    patch(body.querySelector('[data-region="status"]'), renderStatusCard(state));
    for (const name of names) patch(body.querySelector(`[data-region="${name}"]`), CARDS[name](state));
  };
  const watcher = watchDevice(controller, {
    signal: ctx.signal,
    onChange: () => {
      if (!alive()) return;
      refreshRegion(body.querySelector('[data-region="connection-box"]'), html`${renderConnection(state.device)}${renderOldFirmware(state.device)}`);
      refreshRegion(body.querySelector('[data-region="status"]'), renderStatusCard(state));
      for (const name of ['levels', 'reboot']) refreshRegion(body.querySelector(`[data-region="${name}"]`), CARDS[name](state));
    },
  });

  const offInput = on(root, 'input', 'input[type="range"]', (event, input) => {
    const out = root.querySelector(`[data-output="${input.name}"]`);
    if (out) out.textContent = `${input.value} %`;
  });

  const offSubmit = on(root, 'submit', 'form[data-form]', async (event, form) => {
    event.preventDefault();
    const name = form.dataset.form;
    const data = new FormData(form);
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    button.textContent = 'Guardando…';
    try {
      if (name === 'levels') {
        const changes = changedLevels(state.device, data);
        if (!Object.keys(changes).length) ctx.toast('No cambiaste nada.', { kind: 'info' });
        else {
          await controller.save('save-levels', () => ctx.api.saveDevice(changes));
          ctx.toast(savedMessage(state.device), { kind: 'ok' });
          watcher.kick();
        }
      } else {
        await controller.saveSettings('save-name', { device_name: String(data.get('device_name') ?? '').trim() });
        ctx.toast('Listo, nombre guardado.', { kind: 'ok' });
      }
    } catch (err) {
      ctx.toast(`No pude guardar. ${errorText(err)}`, { kind: 'error' });
    }
    renderCards(name);
  });

  const offClick = on(root, 'click', '[data-action]', async (event, el) => {
    const action = el.dataset.action;
    if (action === 'reload') {
      renderAll();
      await controller.load();
      renderAll();
      return;
    }
    if (action !== 'reboot' && action !== 'cancel-reboot') return;
    const cancel = action === 'cancel-reboot';
    if (!cancel) {
      const ok = await confirmDialog(doc, {
        title: '¿Reiniciar a Clawdin?',
        body: state.device.online
          ? html`<p>Clawdin está en línea: se reinicia en unos segundos y vuelve solo.</p>`
          : html`<p>Se reinicia la próxima vez que se conecte (cuando lo despertás). Si en ese momento le estás hablando, se corta la charla.</p>`,
        confirmLabel: 'Reiniciar',
      });
      if (!ok) return;
    }
    try {
      await controller.save(action, () => ctx.api.rebootDevice({ cancel }));
      const later = state.device.online ? 'se reinicia en unos segundos.' : 'se reinicia la próxima vez que se conecte.';
      ctx.toast(cancel ? 'Listo, no se reinicia.' : `Anotado: ${later}`, { kind: 'ok' });
      watcher.kick();
    } catch (err) {
      ctx.toast(`No pude guardarlo. ${errorText(err)}`, { kind: 'error' });
    }
    renderCards('reboot');
  });

  renderAll();
  controller.load().then(() => {
    renderAll();
    watcher.schedule();
  });
  return () => {
    offInput();
    offSubmit();
    offClick();
  };
}
