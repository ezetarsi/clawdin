// Formatos para mostrar: tamaños, fechas, versiones y changelogs.

import { html } from './dom.js';

const LOCALE = 'es-AR';

/**
 * Lo mismo que acepta el Studio (VERSION_RE de server/clawdin/studio_api/firmware.py):
 * de 2 a 4 números de hasta 5 cifras, sin ceros a la izquierda. xiaozhi
 * (Ota::ParseVersion) compara números separados por puntos.
 */
export const VERSION_RE = /^(0|[1-9]\d{0,4})(\.(0|[1-9]\d{0,4})){1,3}$/;

export function isValidVersion(value) {
  return typeof value === 'string' && VERSION_RE.test(value.trim());
}

/**
 * Compara versiones como xiaozhi: número por número, y si una es prefijo de
 * la otra gana la más larga (1.2.1 > 1.2). Las que no son numéricas van al
 * final y se comparan como texto.
 */
export function compareVersions(a, b) {
  const va = isValidVersion(a);
  const vb = isValidVersion(b);
  if (!va || !vb) {
    if (va !== vb) return va ? 1 : -1;
    return String(a ?? '').localeCompare(String(b ?? ''));
  }
  const pa = a.trim().split('.').map(Number);
  const pb = b.trim().split('.').map(Number);
  for (let i = 0; i < Math.min(pa.length, pb.length); i++) {
    if (pa[i] !== pb[i]) return pa[i] > pb[i] ? 1 : -1;
  }
  return pa.length === pb.length ? 0 : pa.length > pb.length ? 1 : -1;
}

/** Copia ordenada de mayor a menor versión. */
export function sortVersionsDesc(list) {
  return [...list].sort((x, y) => compareVersions(y.version, x.version));
}

export function formatBytes(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return '';
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB'];
  let value = n / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit++;
  }
  const digits = value >= 100 ? 0 : 1;
  const text = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: digits }).format(value);
  return `${text} ${units[unit]}`;
}

export function formatPercent(fraction) {
  const pct = Math.max(0, Math.min(100, Math.floor(Number(fraction) * 100)));
  return `${pct} %`;
}

/** Fecha y hora en castellano. Si no se entiende, devuelve el texto tal cual. */
export function formatDate(value, { withTime = true } = {}) {
  if (value == null || value === '') return '';
  const date = typeof value === 'number' ? new Date(value < 1e12 ? value * 1000 : value) : new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const options = withTime ? { dateStyle: 'medium', timeStyle: 'short' } : { dateStyle: 'medium' };
  return new Intl.DateTimeFormat(LOCALE, options).format(date);
}

export function shortHash(hash, length = 12) {
  const text = String(hash ?? '');
  return text.length > length ? `${text.slice(0, length)}…` : text;
}

/** "clawdin-consola-20261004-234501.txt" */
export function timestampForFile(date = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}${p(date.getMonth() + 1)}${p(date.getDate())}-${p(date.getHours())}${p(date.getMinutes())}${p(date.getSeconds())}`;
}

export function timeOfDay(date) {
  const p = (n, w = 2) => String(n).padStart(w, '0');
  return `${p(date.getHours())}:${p(date.getMinutes())}:${p(date.getSeconds())}.${p(date.getMilliseconds(), 3)}`;
}

/**
 * Changelog a HTML seguro. Acepta una lista de textos o un texto con líneas:
 * las que empiezan con "- " o "* " son ítems, las que empiezan con "#" son
 * títulos chicos y el resto, párrafos.
 */
export function renderChangelog(changelog) {
  if (changelog == null || changelog === '') {
    return html`<p class="muted">Sin notas de la versión.</p>`;
  }
  if (Array.isArray(changelog)) {
    const items = changelog.map((item) => String(item ?? '').trim()).filter(Boolean);
    if (!items.length) return html`<p class="muted">Sin notas de la versión.</p>`;
    return html`<ul class="changelog">${items.map((item) => html`<li>${item}</li>`)}</ul>`;
  }
  const blocks = [];
  let list = null;
  for (const rawLine of String(changelog).split(/\r?\n/)) {
    const line = rawLine.trim();
    const item = line.match(/^[-*•]\s+(.*)$/);
    if (item) {
      if (!list) {
        list = [];
        blocks.push({ type: 'list', items: list });
      }
      list.push(item[1]);
      continue;
    }
    list = null;
    if (!line) continue;
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    blocks.push(heading ? { type: 'heading', text: heading[1] } : { type: 'p', text: line });
  }
  if (!blocks.length) return html`<p class="muted">Sin notas de la versión.</p>`;
  return html`<div class="changelog">${blocks.map((b) => {
    if (b.type === 'list') return html`<ul>${b.items.map((t) => html`<li>${t}</li>`)}</ul>`;
    if (b.type === 'heading') return html`<p class="changelog-title">${b.text}</p>`;
    return html`<p>${b.text}</p>`;
  })}</div>`;
}
