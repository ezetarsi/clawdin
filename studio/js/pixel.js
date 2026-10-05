// Dibujos de píxeles con rectángulos SVG: el logo de Clawd y los íconos.
//
// Cada dibujo es una lista de filas; cada carácter es un píxel. '.' es
// transparente y el resto se pinta con el color de `colors`.

import { html, raw, escapeHtml } from './dom.js';

// Clawd tal como aparece en la bienvenida de Claude Code (los caracteres de
// bloque ▐▛███▜▌ / ▝▜█████▛▘ / ▘▘ ▝▝, a píxeles cuadrados): cuerpo, ojos,
// pinzas a los costados y cuatro patitas.
export const CLAWD = [
  '..############..',
  '..############..',
  '..##e######e##..',
  '..##e######e##..',
  '################',
  '################',
  '..############..',
  '..############..',
  '...#.#....#.#...',
  '...#.#....#.#...',
];

export const ICONS = {
  home: [
    '...##...',
    '..####..',
    '.######.',
    '########',
    '.##..##.',
    '.##..##.',
    '.##..##.',
    '.######.',
  ],
  chip: [
    '..#..#..',
    '.######.',
    '##....##',
    '.#.##.#.',
    '.#.##.#.',
    '##....##',
    '.######.',
    '..#..#..',
  ],
  terminal: [
    '########',
    '#......#',
    '#.#....#',
    '#..#...#',
    '#.#.##.#',
    '#......#',
    '########',
    '........',
  ],
  download: [
    '...##...',
    '...##...',
    '...##...',
    '.######.',
    '..####..',
    '...##...',
    '#......#',
    '########',
  ],
  speaker: [
    '...#..#.',
    '..##...#',
    '####.#.#',
    '####.#.#',
    '####.#.#',
    '..##...#',
    '...#..#.',
    '........',
  ],
  heart: [
    '.##..##.',
    '########',
    '########',
    '########',
    '.######.',
    '..####..',
    '...##...',
    '........',
  ],
  sliders: [
    '..#.....',
    '########',
    '..#.....',
    '.....#..',
    '########',
    '.....#..',
    '...#....',
    '########',
  ],
  wifi: [
    '.######.',
    '#......#',
    '..####..',
    '.#....#.',
    '...##...',
    '...##...',
    '........',
    '........',
  ],
  sun: [
    '...#....',
    '.#.#.#..',
    '..###...',
    '#######.',
    '..###...',
    '.#.#.#..',
    '...#....',
    '........',
  ],
  moon: [
    '..###...',
    '.##.....',
    '##......',
    '##......',
    '##......',
    '.##.....',
    '..###...',
    '........',
  ],
  play: [
    '.#......',
    '.##.....',
    '.###....',
    '.####...',
    '.###....',
    '.##.....',
    '.#......',
    '........',
  ],
  pause: [
    '........',
    '.##..##.',
    '.##..##.',
    '.##..##.',
    '.##..##.',
    '.##..##.',
    '.##..##.',
    '........',
  ],
  stop: [
    '........',
    '.######.',
    '.######.',
    '.######.',
    '.######.',
    '.######.',
    '.######.',
    '........',
  ],
  check: [
    '........',
    '.......#',
    '......##',
    '#....##.',
    '##..##..',
    '.####...',
    '..##....',
    '........',
  ],
  mic: [
    '...##...',
    '..####..',
    '..####..',
    '#.####.#',
    '#.####.#',
    '.#....#.',
    '..####..',
    '...##...',
  ],
  usb: [
    '..####..',
    '..#..#..',
    '.######.',
    '.######.',
    '.######.',
    '.######.',
    '..####..',
    '...##...',
  ],
};

/** Rectángulos agrupando píxeles consecutivos del mismo color en cada fila. */
export function pixelRects(rows) {
  const rects = [];
  rows.forEach((row, y) => {
    let x = 0;
    while (x < row.length) {
      const ch = row[x];
      if (ch === '.' || ch === ' ') {
        x++;
        continue;
      }
      let end = x + 1;
      while (end < row.length && row[end] === ch) end++;
      rects.push({ x, y, w: end - x, h: 1, ch });
      x = end;
    }
  });
  return rects;
}

/**
 * SVG con los píxeles. `title` lo hace accesible (role="img"); sin título
 * queda oculto para lectores de pantalla (decorativo).
 */
export function pixelSvg(rows, { colors = {}, size, className = '', title } = {}) {
  const width = Math.max(...rows.map((r) => r.length));
  const height = rows.length;
  const fill = (ch) => escapeHtml(colors[ch] ?? colors['#'] ?? 'currentColor');
  const body = pixelRects(rows)
    .map((r) => `<rect x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" fill="${fill(r.ch)}"/>`)
    .join('');
  const dims = size ? ` width="${Number(size) * (width / height) || size}" height="${Number(size)}"` : '';
  const a11y = title
    ? html` role="img" aria-label="${title}"`
    : raw(' aria-hidden="true" focusable="false"');
  return html`<svg class="${className}" viewBox="0 0 ${width} ${height}"${raw(dims)} shape-rendering="crispEdges" xmlns="http://www.w3.org/2000/svg"${a11y}>${title ? html`<title>${title}</title>` : ''}${raw(body)}</svg>`;
}

export function clawdLogo({ size = 32, title = null, className = 'logo' } = {}) {
  return pixelSvg(CLAWD, {
    size,
    title,
    className,
    colors: { '#': 'var(--clawd, #D97757)', e: 'var(--clawd-eye, #141413)' },
  });
}

export function icon(name, { size = 16, className = 'icon', title = null } = {}) {
  const rows = ICONS[name];
  if (!rows) return raw('');
  return pixelSvg(rows, { size, className, title });
}
