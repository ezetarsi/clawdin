// Personalidad y horarios: cómo es Clawdin (lo lee el servidor en cada respuesta),
// el modo oficina o drama y el horario de noche (se aplican cuando se conecta).

import { attr, html, on, patch } from '../dom.js';
import { badge, errorBox, errorText, icon, loadingBox, pageHeader } from '../ui.js';
import {
  createDeviceController,
  pendingBadge,
  refreshRegion,
  renderConnection,
  renderDeviceError,
  renderOldFirmware,
  savedMessage,
  watchDevice,
} from './device-common.js';

export const TONES = [
  { id: 'normal', label: 'Como siempre', text: 'Compinche, cálido y con alguna ocurrencia.' },
  { id: 'tierno', label: 'Más tierno', text: 'Dulce, cariñoso y con mucha paciencia.' },
  { id: 'gracioso', label: 'Más gracioso', text: 'Tira más chistes y ocurrencias, sin pasarse.' },
  { id: 'serio', label: 'Más serio', text: 'Directo y concreto, sin chistes ni cargadas.' },
];

export const TALK_LEVELS = [
  { id: 'poco', label: 'Poquito', text: 'Una oración corta, dos como mucho.' },
  { id: 'normal', label: 'Normal', text: 'De una a tres oraciones.' },
  { id: 'mucho', label: 'Bastante', text: 'Hasta cuatro o cinco si el tema da.' },
];

export const DEFAULT_NIGHT = { enabled: true, start: 23, end: 8 };

export function hourLabel(hour) {
  return `${String(hour).padStart(2, '0')}:00`;
}

/** "De 23:00 a 08:00", o que no hay horario de noche. */
export function describeNight(night) {
  if (!night || !night.enabled) return 'Sin horario de noche: de día todo el día.';
  return `De ${hourLabel(night.start)} a ${hourLabel(night.end)}.`;
}

function radios(name, options, current, describedBy = '') {
  return options.map((o) => html`<label class="check-inline">
    <input type="radio" name="${name}" value="${o.id}"${attr('checked', o.id === current)}${describedBy ? html` aria-describedby="${describedBy}"` : ''}>
    <span><strong>${o.label}</strong> <span class="muted">${o.text}</span></span>
  </label>`);
}

function hourSelect(id, name, value) {
  const hours = Array.from({ length: 24 }, (_, h) => h);
  return html`<select id="${id}" name="${name}">${hours.map((h) => html`<option value="${h}"${attr('selected', h === value)}>${hourLabel(h)}</option>`)}</select>`;
}

function saveButton(key, saving) {
  return html`<div class="actions"><button type="submit" class="btn btn-primary" data-key="${key}"${attr('disabled', Boolean(saving))}>
    ${saving === key ? 'Guardando…' : 'Guardar'}</button></div>`;
}

export function renderPersonalityCard(state) {
  const personality = state.settings.personality ?? {};
  return html`<section class="card" aria-labelledby="como-es-titulo">
    <h2 id="como-es-titulo">Cómo es</h2>
    <p class="hint">Esto no espera a que Clawdin se conecte: vale desde su próxima respuesta.</p>
    <form data-form="personality">
      <fieldset><legend>Personalidad</legend>${radios('tone', TONES, personality.tone ?? 'normal')}</fieldset>
      <fieldset><legend>Cuánto habla</legend>${radios('talk', TALK_LEVELS, personality.talk ?? 'normal')}</fieldset>
      ${saveButton('save-personality', state.saving)}
    </form>
  </section>`;
}

export function renderModeCard(state) {
  const { device } = state;
  const drama = device.settings.drama_mode === true;
  return html`<section class="card" aria-labelledby="modo-titulo">
    <h2 id="modo-titulo">Festejos ${pendingBadge(device, 'drama_mode')}</h2>
    <form data-form="mode">
      <fieldset><legend class="sr-only">Modo</legend>
        ${radios('mode', [
          { id: 'oficina', label: 'Modo oficina', text: 'Se mueve tranquilo y no hace ruido.' },
          { id: 'drama', label: 'Modo drama', text: 'Reacciones grandes y sonidos (de día).' },
        ], drama ? 'drama' : 'oficina')}
      </fieldset>
      ${saveButton('save-mode', state.saving)}
    </form>
    ${renderDeviceError(device, 'drama_mode')}
  </section>`;
}

export function renderNightCard(state) {
  const { device } = state;
  const night = device.settings.night ?? DEFAULT_NIGHT;
  const reported = device.reported?.night;
  return html`<section class="card" aria-labelledby="noche-titulo">
    <h2 id="noche-titulo">Horario de noche ${pendingBadge(device, 'night')}</h2>
    <p>De noche baja el brillo, se duerme enseguida y deja los festejos para la mañana.</p>
    <form data-form="night">
      <label class="check-inline"><input type="checkbox" name="enabled"${attr('checked', night.enabled)}> Usar horario de noche</label>
      <div class="input-row input-row-wrap">
        <label for="noche-desde">Desde las</label>${hourSelect('noche-desde', 'start', night.start)}
        <label for="noche-hasta">hasta las</label>${hourSelect('noche-hasta', 'end', night.end)}
      </div>
      ${saveButton('save-night', state.saving)}
    </form>
    ${reported ? html`<p class="hint">Lo que tenía la última vez que se conectó: ${describeNight(reported)}</p>` : ''}
    ${renderDeviceError(device, 'night')}
  </section>`;
}

export function renderRemindersCard() {
  return html`<section class="card soon-card" aria-labelledby="recordatorios-titulo">
    <div class="soon-icon">${icon('pause', { size: 40 })}</div>
    <div>
      <h2 id="recordatorios-titulo">Recordatorios y pomodoros con horario ${badge('Todavía no', 'soon')}</h2>
      <p>Clawdin todavía no tiene alarmas propias, así que no puede avisarte a una hora fija aunque esté sin conexión.
        Por ahora el pomodoro se arranca hablándole: «Hola Clawdin, arrancá un pomodoro».</p>
    </div>
  </section>`;
}

export function renderPersonality(state, now = Date.now()) {
  if (state.status === 'loading') return loadingBox('Preguntando cómo está Clawdin…');
  if (state.status === 'error') return errorBox(state.error, { retry: 'reload', title: 'No pude traer los ajustes' });
  return html`<div data-region="connection-box">${renderConnection(state.device, now)}${renderOldFirmware(state.device)}</div>
    <div data-region="personality">${renderPersonalityCard(state)}</div>
    <div data-region="mode">${renderModeCard(state)}</div>
    <div data-region="night">${renderNightCard(state)}</div>
    ${renderRemindersCard()}`;
}

export function renderPersonalityPage() {
  return html`${pageHeader('Personalidad y horarios', 'Cómo es Clawdin, cuánto habla y a qué hora se va a dormir.')}
  <div data-region="body"></div>`;
}

/** Lo que mandó cada formulario (un FormData), ya con los tipos que espera la API. */
export function readForm(name, data) {
  if (name === 'personality') return { personality: { tone: data.get('tone') || 'normal', talk: data.get('talk') || 'normal' } };
  if (name === 'mode') return { drama_mode: data.get('mode') === 'drama' };
  const start = Number(data.get('start'));
  const end = Number(data.get('end'));
  return { night: { enabled: data.get('enabled') === 'on' && start !== end, start, end } };
}

export function mount(root, ctx) {
  const controller = createDeviceController(ctx.api, { withSettings: true });
  const { state } = controller;
  patch(root, renderPersonalityPage());
  const body = root.querySelector('[data-region="body"]');
  const alive = () => !ctx.signal.aborted;
  const renderAll = () => alive() && patch(body, renderPersonality(state));
  const CARDS = { personality: renderPersonalityCard, mode: renderModeCard, night: renderNightCard };
  // Sólo la tarjeta que se guardó (y el aviso de arriba): las otras pueden tener cambios sin guardar.
  const renderCard = (name) => {
    if (!alive()) return;
    patch(body.querySelector('[data-region="connection-box"]'), html`${renderConnection(state.device)}${renderOldFirmware(state.device)}`);
    patch(body.querySelector(`[data-region="${name}"]`), CARDS[name](state));
  };
  // Lo que cambió del aparato (en línea, ya aplicado): el aviso y las tarjetas del aparato.
  const watcher = watchDevice(controller, {
    signal: ctx.signal,
    onChange: () => {
      if (!alive()) return;
      refreshRegion(body.querySelector('[data-region="connection-box"]'), html`${renderConnection(state.device)}${renderOldFirmware(state.device)}`);
      for (const name of ['mode', 'night']) refreshRegion(body.querySelector(`[data-region="${name}"]`), CARDS[name](state));
    },
  });

  const offSubmit = on(root, 'submit', 'form[data-form]', async (event, form) => {
    event.preventDefault();
    const name = form.dataset.form;
    const changes = readForm(name, new FormData(form));
    const key = `save-${name}`;
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    button.textContent = 'Guardando…';
    try {
      if (name === 'personality') {
        await controller.saveSettings(key, changes);
        ctx.toast('Listo: Clawdin habla así desde su próxima respuesta.', { kind: 'ok' });
      } else {
        await controller.save(key, () => ctx.api.saveDevice(changes));
        ctx.toast(savedMessage(state.device), { kind: 'ok' });
        watcher.kick();
      }
    } catch (err) {
      ctx.toast(`No pude guardar. ${errorText(err)}`, { kind: 'error' });
    }
    renderCard(name);
  });

  const offClick = on(root, 'click', '[data-action="reload"]', async () => {
    renderAll();
    await controller.load();
    renderAll();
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
