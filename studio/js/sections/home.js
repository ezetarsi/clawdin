// Inicio: Clawdin para hacerle cosquillas, la carita animada, el estado del servidor y atajos.

import { html, on, patch } from '../dom.js';
import { compareVersions, formatDate } from '../format.js';
import { mountMascot, renderMascot } from '../mascot.js';
import { icon } from '../pixel.js';
import { buildHash } from '../router.js';
import { badge, connectFace, errorText, faceFrame, pageHeader } from '../ui.js';
import { DEFAULT_VOICE, isDefaultVoice } from './voice.js';

export function summarizeFirmware(versions) {
  if (!versions.length) return { latest: null, target: null };
  const sorted = [...versions].sort((a, b) => compareVersions(b.version, a.version));
  return { latest: sorted[0], target: versions.find((v) => v.is_ota_target) ?? null };
}

export function renderStatus(state) {
  const row = (label, value) => html`<div class="status-row"><dt>${label}</dt><dd>${value}</dd></div>`;
  const pending = html`<span class="muted">Consultando…</span>`;

  let server = pending;
  if (state.health.status === 'ok') server = html`${badge('En línea', 'ok')}${state.health.version ? html` <span class="muted">versión ${state.health.version}</span>` : ''}`;
  else if (state.health.status === 'error') server = html`${badge('Sin conexión', 'error')} <span class="muted">${errorText(state.health.error)}</span>`;

  let firmware = pending;
  if (state.firmware.status === 'ok') {
    const { latest, target } = state.firmware;
    if (!latest) firmware = html`<span class="muted">Todavía no hay versiones publicadas.</span> <a href="#/actualizaciones">Subir una</a>`;
    else {
      firmware = html`${target ? html`Destino OTA: <strong>${target.version}</strong>` : html`<span class="muted">Sin destino OTA.</span>`}
        <span class="muted">· La más nueva: ${latest.version}${latest.date ? html` (${formatDate(latest.date, { withTime: false })})` : ''}</span>`;
    }
  } else if (state.firmware.status === 'error') firmware = html`<span class="muted">${errorText(state.firmware.error)}</span>`;

  let voice = pending;
  if (state.voice.status === 'ok') {
    const label = state.voice.label || state.voice.id;
    voice = html`<strong>${label}</strong>${state.voice.isDefault ? html` <span class="muted">(por defecto)</span>` : ''}`;
  } else if (state.voice.status === 'error') voice = html`<span class="muted">${errorText(state.voice.error)}</span>`;

  return html`<dl class="status-list">
    ${row('Servidor', server)}
    ${row('Firmware', firmware)}
    ${row('Voz', voice)}
  </dl>`;
}

const SHORTCUTS = [
  { path: '/firmware', icon: 'usb', title: 'Instalar por USB', text: 'Grabá el firmware con el cable, desde el navegador.' },
  { path: '/consola', icon: 'terminal', title: 'Ver la consola', text: 'Lo que Clawdin escribe por el USB, en vivo, y mandarle la línea del relay.' },
  { path: '/actualizaciones', icon: 'download', title: 'Publicar una actualización', text: 'Subí un build y Clawdin se actualiza solo por WiFi.' },
  { path: '/voz', icon: 'speaker', title: 'Elegir la voz', text: 'Escuchá las voces de robotito y quedate con una.' },
  { path: '/hablar', icon: 'mic', title: 'Hablar con Clawdin', text: 'Charlá desde la compu, sin la placa.' },
  { path: '/personalidad', icon: 'heart', title: 'Personalidad y horarios', text: 'Más tierno, más gracioso o más serio, y a qué hora se va a dormir.' },
  { path: '/dispositivo', icon: 'sliders', title: 'Dispositivo', text: 'Brillo, volumen, batería y la última vez que se conectó.' },
  { path: '/wifi', icon: 'wifi', title: 'Redes WiFi', text: 'Las redes que conoce: agregá o borrá sin el modo configuración.' },
];

export function renderHome() {
  return html`<div class="home-hero">
    ${pageHeader('Clawdin Studio', 'Desde acá instalás el firmware, mirás la consola, publicás actualizaciones, elegís la voz y la personalidad de Clawdin, lo ajustás y charlás con él.')}
    <div class="home-mascot">
      ${renderMascot({ size: 88, className: 'mascot-hero' })}
      <p class="mascot-hint" aria-hidden="true">Hacele cosquillas</p>
    </div>
  </div>
  <div class="home-grid">
    <section class="card face-card" aria-labelledby="cara-titulo">
      <h2 id="cara-titulo">Así se ve Clawdin</h2>
      ${faceFrame({ title: 'Cara de Clawdin: vista previa de los gestos' })}
      <div class="field-inline">
        <label for="gesto">Gesto</label>
        <select id="gesto" data-key="gesto" disabled>
          <option value="">Ronda automática</option>
        </select>
      </div>
      <p class="hint"><a href="face/index.html" target="_blank" rel="noopener">Ver los 40 gestos en otra pestaña</a> (con el estilo y el lugar).</p>
    </section>
    <section class="card" aria-labelledby="estado-titulo">
      <h2 id="estado-titulo">Estado</h2>
      <div data-region="status"></div>
    </section>
  </div>
  <section aria-labelledby="atajos-titulo" class="shortcuts">
    <h2 id="atajos-titulo" class="section-title">¿Qué querés hacer?</h2>
    <ul class="shortcut-grid">
      ${SHORTCUTS.map((s) => html`<li><a class="card shortcut" href="${buildHash(s.path)}">
        <span class="shortcut-icon">${icon(s.icon, { size: 24 })}</span>
        <span class="shortcut-title">${s.title}</span>
        <span class="shortcut-text">${s.text}</span>
      </a></li>`)}
    </ul>
  </section>`;
}

/** La versión que informa /api/health: la API del Studio la manda como api_version. */
export function healthVersion(data) {
  for (const key of ['version', 'api_version']) {
    if (typeof data?.[key] === 'string' && data[key].trim()) return data[key].trim();
  }
  return null;
}

export async function loadHomeStatus(api, state, onChange) {
  const tasks = [
    api.health().then(
      (data) => {
        state.health = { status: 'ok', version: healthVersion(data) };
      },
      (error) => {
        state.health = { status: 'error', error };
      },
    ),
    api.listFirmwareVersions().then(
      (versions) => {
        state.firmware = { status: 'ok', ...summarizeFirmware(versions) };
      },
      (error) => {
        state.firmware = { status: 'error', error };
      },
    ),
    Promise.all([api.getSettings(), api.listVoices()]).then(
      ([settings, voices]) => {
        const id = settings.voice_preset || DEFAULT_VOICE;
        const voice = voices.find((v) => v.id === id);
        state.voice = { status: 'ok', id, label: voice?.label ?? id, isDefault: isDefaultVoice(settings) };
      },
      (error) => {
        state.voice = { status: 'error', error };
      },
    ),
  ];
  for (const task of tasks) task.then(onChange);
  await Promise.all(tasks);
}

export function mount(root, ctx) {
  const state = { health: { status: 'loading' }, firmware: { status: 'loading' }, voice: { status: 'loading' } };
  patch(root, renderHome());
  const statusEl = root.querySelector('[data-region="status"]');
  const render = () => patch(statusEl, renderStatus(state));
  render();
  loadHomeStatus(ctx.api, state, () => {
    if (!ctx.signal.aborted) render();
  });

  const frame = root.querySelector('iframe.face-frame');
  const select = root.querySelector('#gesto');
  const face = connectFace(frame);
  face.onReady((gestures) => {
    const groups = new Map();
    for (const g of gestures) {
      if (!groups.has(g.category)) groups.set(g.category, []);
      groups.get(g.category).push(g);
    }
    const names = { conversacion: 'Conversación', claude: 'Claude Code', fisico: 'Físico', sistema: 'Sistema', ambiente: 'Ambiente' };
    select.insertAdjacentHTML('beforeend', String(html`${[...groups].map(([cat, list]) => html`<optgroup label="${names[cat] ?? cat}">
      ${list.map((g) => html`<option value="${g.id}">${g.label}</option>`)}
    </optgroup>`)}`));
    select.disabled = false;
  });
  const off = on(root, 'change', '#gesto', (event, el) => {
    if (el.value) face.setGesture(el.value);
    else face.cycle();
  });
  // Al final: si algo de arriba falla, no queda un Clawdin con timers sin nadie que lo desmonte.
  const mascot = mountMascot(root.querySelector('.home-mascot [data-mascot]'), { win: root.ownerDocument?.defaultView ?? undefined });
  return () => {
    off();
    face.destroy();
    mascot.destroy();
  };
}
