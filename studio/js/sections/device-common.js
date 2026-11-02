// Lo que comparten Personalidad y horarios, Dispositivo y Redes WiFi.
//
// El Studio no le habla a Clawdin en vivo: Clawdin se conecta al servidor sólo
// cuando lo despertás, y un ratito. Lo que se cambia acá queda guardado en el
// servidor y se aplica la próxima vez que se conecte; lo que se muestra del
// aparato es lo que contó esa última vez (ver server/clawdin/device_sync).

import { html } from '../dom.js';
import { formatDate } from '../format.js';
import { badge } from '../ui.js';

export const APPLIES_LATER = 'Se aplica cuando se conecte';

/** "hace 5 minutos", "hace 2 horas", "ayer"... o la fecha, si pasó más de una semana. */
export function timeAgo(value, now = Date.now()) {
  const when = new Date(value).getTime();
  if (!Number.isFinite(when)) return '';
  const seconds = Math.max(0, Math.round((now - when) / 1000));
  const plural = (n, one, many) => `hace ${n} ${n === 1 ? one : many}`;
  if (seconds < 60) return 'hace un momento';
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return plural(minutes, 'minuto', 'minutos');
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return plural(hours, 'hora', 'horas');
  const days = Math.floor(hours / 24);
  if (days === 1) return 'ayer';
  if (days < 7) return plural(days, 'día', 'días');
  return `el ${formatDate(value, { withTime: false })}`;
}

/** "UTC−3" (con el signo menos de verdad), "UTC", "UTC+5:30". */
export function formatUtcOffset(hours) {
  if (typeof hours !== 'number' || !Number.isFinite(hours)) return '';
  if (hours === 0) return 'UTC';
  const sign = hours < 0 ? '−' : '+';
  const abs = Math.abs(hours);
  const whole = Math.floor(abs);
  const minutes = Math.round((abs - whole) * 60);
  return `UTC${sign}${whole}${minutes ? `:${String(minutes).padStart(2, '0')}` : ''}`;
}

/** El aviso de arriba de cada sección: cuándo se aplica y cuándo se conectó por última vez. */
export function renderConnection(device, now = Date.now()) {
  if (!device?.last_seen) {
    return html`<div class="notice notice-warn" data-region="connection">
      <p><strong>Clawdin todavía no se conectó a este servidor.</strong> Lo que cambies acá queda guardado y se aplica la primera vez que se conecte: despertalo diciéndole «Hola Clawdin» o con el botón BOOT.</p>
    </div>`;
  }
  return html`<div class="notice" data-region="connection">
    <p>Los cambios se aplican <strong>la próxima vez que Clawdin se conecte</strong>: cuando lo despertás diciéndole «Hola Clawdin» o con el botón BOOT.
    Se conectó por última vez <strong>${timeAgo(device.last_seen, now)}</strong> <span class="muted">(${formatDate(device.last_seen)})</span>.</p>
  </div>`;
}

export function pendingBadge(device, key) {
  return device?.pending?.includes(key) ? badge(APPLIES_LATER, 'accent') : '';
}

/** El problema que hubo la última vez que se quiso aplicar algo (lo anota el servidor). */
export function renderDeviceError(device, key) {
  const message = device?.errors?.[key];
  return message ? html`<p class="notice notice-warn small" role="status">${message}</p>` : '';
}

/** Firmware viejo: no tiene alguna de las herramientas que usa el Studio. */
export function renderOldFirmware(device) {
  if (!device?.missing_tools?.length) return '';
  return html`<p class="notice notice-warn small">El firmware que tiene Clawdin${device.firmware_version ? html` (${device.firmware_version})` : ''} no sabe hacer algunas de estas cosas todavía.
    Publicá una versión nueva en <a href="#/actualizaciones">Actualizaciones</a>: lo pendiente se aplica solo después.</p>`;
}

/**
 * Estado y acciones de una sección del aparato: load() y save(fn), donde fn
 * es el pedido a la API (devuelve el estado nuevo del aparato).
 */
export function createDeviceController(api, { withSettings = false } = {}) {
  const state = {
    status: 'loading', // loading | ready | error
    device: null,
    settings: {},
    saving: null,
    error: null,
  };
  return {
    state,

    async load() {
      state.status = 'loading';
      state.error = null;
      try {
        const [device, settings] = await Promise.all([api.getDevice(), withSettings ? api.getSettings() : null]);
        state.device = device;
        if (settings) state.settings = settings;
        state.status = 'ready';
      } catch (err) {
        state.status = 'error';
        state.error = err;
      }
    },

    /** Corre un pedido que cambia el aparato. `what` marca qué se está guardando (para los botones). */
    async save(what, request) {
      if (state.saving) return false;
      state.saving = what;
      try {
        state.device = await request();
        return true;
      } finally {
        state.saving = null;
      }
    },

    /** Guarda ajustes del Studio (settings.json) mandando el objeto entero, como la página de Voz. */
    async saveSettings(what, changes) {
      if (state.saving) return false;
      state.saving = what;
      try {
        const response = await api.saveSettings({ ...state.settings, ...changes });
        if (response && typeof response === 'object' && !Array.isArray(response)) state.settings = response;
        else state.settings = { ...state.settings, ...changes };
        return true;
      } finally {
        state.saving = null;
      }
    },
  };
}
