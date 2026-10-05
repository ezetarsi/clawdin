// Copia el mockup de la cara (design/mockup/clawd_face_v2.widget.html, la
// fuente de verdad de los gestos) al Studio: studio/face/index.html (el HTML)
// y studio/face/face.js (el script, aparte para no necesitar scripts inline).
// El servidor sólo publica studio/, por eso hace falta la copia.
//
// Si cambiás el widget, corré:   node studio/tools/sync_face.mjs
// El test del Studio falla si la copia quedó vieja.

import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
export const STUDIO_DIR = join(HERE, '..');
export const WIDGET_PATH = join(STUDIO_DIR, '..', 'design', 'mockup', 'clawd_face_v2.widget.html');
export const PAGE_PATH = join(STUDIO_DIR, 'face', 'index.html');
export const SCRIPT_PATH = join(STUDIO_DIR, 'face', 'face.js');

const NOTE = 'generado por studio/tools/sync_face.mjs a partir de design/mockup/clawd_face_v2.widget.html; no editar a mano';

export function buildFacePage(widgetHtml) {
  const text = widgetHtml.replace(/\r\n/g, '\n').trim();
  const match = text.match(/<script>([\s\S]*)<\/script>\s*$/);
  if (!match) throw new Error('El widget tiene que terminar con un único <script>.');
  const fragment = text.slice(0, match.index).trim();
  const script = match[1].trim();
  const page = `<!doctype html>
<html lang="es-AR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cara de Clawdin</title>
<meta name="description" content="Los 40 gestos de la cara de Clawdin en la pantalla redonda de 466 px.">
<link rel="icon" href="../favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="face.css">
</head>
<body>
<main>
<!-- widget:inicio (${NOTE}) -->
${fragment}
<!-- widget:fin -->
</main>
<script src="face.js"></script>
<script src="preview.js"></script>
</body>
</html>
`;
  const js = `// ${NOTE}.\n${script}\n`;
  return { page, js };
}

function main() {
  const { page, js } = buildFacePage(readFileSync(WIDGET_PATH, 'utf8'));
  writeFileSync(PAGE_PATH, page);
  writeFileSync(SCRIPT_PATH, js);
  console.log(`escrito ${PAGE_PATH} (${page.length} bytes) y ${SCRIPT_PATH} (${js.length} bytes)`);
}

const invoked = process.argv[1] ? resolve(process.argv[1]).toLowerCase() : '';
if (invoked === fileURLToPath(import.meta.url).toLowerCase()) main();
