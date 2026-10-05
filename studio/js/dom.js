// Helpers de HTML y DOM sin framework.
//
// `html` es un template tag que escapa todo lo que se interpola, salvo lo que
// ya es SafeHtml (otro `html` o `raw`). Así los textos que vienen de la API
// (changelogs, nombres de voces) nunca se interpretan como HTML.
//
// Nada de este módulo toca `document` al importarse: los tests lo cargan en Node.

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export class SafeHtml {
  constructor(value) {
    this.value = String(value);
  }
  toString() {
    return this.value;
  }
}

export function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ESCAPES[c]);
}

/** Marca un texto como HTML ya seguro. Usar sólo con texto propio, nunca con datos de la API. */
export function raw(value) {
  return value instanceof SafeHtml ? value : new SafeHtml(value ?? '');
}

function renderValue(value) {
  if (value == null || value === false || value === true) return '';
  if (value instanceof SafeHtml) return value.value;
  if (Array.isArray(value)) return value.map(renderValue).join('');
  return escapeHtml(value);
}

export function html(strings, ...values) {
  let out = strings[0];
  for (let i = 0; i < values.length; i++) {
    out += renderValue(values[i]) + strings[i + 1];
  }
  return new SafeHtml(out);
}

/** Atributo booleano: html`<button ${attr('disabled', cond)}>` */
export function attr(name, on) {
  return on ? raw(` ${name}`) : raw('');
}

/** Clases condicionales: cls('btn', {activo: x}) -> "btn activo" */
export function cls(...parts) {
  const out = [];
  for (const part of parts) {
    if (!part) continue;
    if (typeof part === 'string') out.push(part);
    else for (const [name, on] of Object.entries(part)) if (on) out.push(name);
  }
  return out.join(' ');
}

/**
 * Sólo deja pasar URLs http(s) o rutas relativas. Cualquier otro esquema
 * (javascript:, data:, blob:...) devuelve null.
 */
export function safeUrl(value, base) {
  if (typeof value !== 'string' || value.trim() === '') return null;
  try {
    const fallbackBase = 'https://studio.invalid/';
    const resolved = new URL(value, base || globalThis.location?.href || fallbackBase);
    if (resolved.protocol !== 'https:' && resolved.protocol !== 'http:') return null;
    return value;
  } catch {
    return null;
  }
}

/**
 * Reemplaza el contenido de `container` y devuelve el foco al elemento que lo
 * tenía (se reconoce por `data-key` o `id`), así una actualización no deja al
 * que usa teclado perdido al principio de la página.
 */
export function patch(container, content) {
  const doc = container.ownerDocument;
  const active = doc.activeElement;
  let key = null;
  if (active && container.contains(active)) {
    key = active.getAttribute('data-key') || (active.id ? `#${active.id}` : null);
  }
  container.innerHTML = String(content);
  if (key) {
    const target = key.startsWith('#')
      ? container.querySelector(`[id="${cssEscape(key.slice(1))}"]`)
      : container.querySelector(`[data-key="${cssEscape(key)}"]`);
    if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
  }
}

function cssEscape(value) {
  if (globalThis.CSS?.escape) return globalThis.CSS.escape(value);
  return String(value).replace(/["\\]/g, '\\$&');
}

/**
 * Delegación de eventos: on(root, 'click', '[data-action]', (event, el) => ...).
 * Devuelve una función para sacar el listener.
 */
export function on(root, type, selector, handler, options) {
  const listener = (event) => {
    const el = event.target?.closest?.(selector);
    if (el && root.contains(el)) handler(event, el);
  };
  root.addEventListener(type, listener, options);
  return () => root.removeEventListener(type, listener, options);
}

/** Descarga un texto o Blob como archivo en el navegador. */
export function downloadFile(name, content, type = 'text/plain;charset=utf-8') {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.rel = 'noopener';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
