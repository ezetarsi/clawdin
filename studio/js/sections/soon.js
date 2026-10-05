// Secciones de la v2: por ahora sólo cuentan qué va a haber.

import { html, patch } from '../dom.js';
import { icon } from '../pixel.js';
import { badge } from '../ui.js';

export const SOON = {
  personalidad: {
    title: 'Personalidad y horarios',
    icon: 'heart',
    lead: 'Cómo es Clawdin y a qué hora hace cada cosa.',
    items: [
      'Ajustar la personalidad: más tierno, más gracioso o más serio, y cuánto habla.',
      'Elegir entre el modo oficina y el modo drama para los festejos.',
      'El horario de noche (hoy de 23 a 8): cuándo baja el brillo y se va a dormir.',
      'Recordatorios y pomodoros con horario fijo.',
    ],
  },
  dispositivo: {
    title: 'Dispositivo',
    icon: 'sliders',
    lead: 'Los ajustes de la placa, sin tener que hablarle.',
    items: [
      'Brillo y volumen.',
      'Nombre del aparato y zona horaria.',
      'Ver la versión instalada, la batería y la última vez que se conectó.',
      'Reiniciarlo desde acá.',
    ],
  },
  wifi: {
    title: 'Redes WiFi',
    icon: 'wifi',
    lead: 'Las redes que Clawdin conoce.',
    items: [
      'Ver las redes guardadas y cuál está usando.',
      'Agregar una red nueva o borrar una vieja sin entrar al modo configuración.',
    ],
  },
};

export function renderSoon(id) {
  const info = SOON[id];
  return html`<header class="page-head">
    <h1 tabindex="-1">${info.title} ${badge('Próximamente', 'soon')}</h1>
    <p class="lead">${info.lead}</p>
  </header>
  <section class="card soon-card" aria-labelledby="soon-titulo">
    <div class="soon-icon">${icon(info.icon, { size: 48 })}</div>
    <div>
      <h2 id="soon-titulo">Todavía no está: llega en la v2</h2>
      <p>Esta sección va a servir para:</p>
      <ul>${info.items.map((item) => html`<li>${item}</li>`)}</ul>
      <p class="muted">Mientras tanto, la voz se elige en <a href="#/voz">Voz</a> y el firmware se actualiza en <a href="#/actualizaciones">Actualizaciones</a>.</p>
    </div>
  </section>`;
}

export function mountSoon(id) {
  return (root) => {
    patch(root, renderSoon(id));
    return () => {};
  };
}
