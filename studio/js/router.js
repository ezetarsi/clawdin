// Rutas por hash (#/firmware?version=1.2.0): funcionan con cualquier servidor
// de archivos estáticos, sin reglas de reescritura.

export const ROUTES = [
  { id: 'inicio', path: '/', label: 'Inicio', icon: 'home', group: 'v1' },
  { id: 'firmware', path: '/firmware', label: 'Firmware', icon: 'chip', group: 'v1' },
  { id: 'consola', path: '/consola', label: 'Consola', icon: 'terminal', group: 'v1' },
  { id: 'actualizaciones', path: '/actualizaciones', label: 'Actualizaciones', icon: 'download', group: 'v1' },
  { id: 'voz', path: '/voz', label: 'Voz', icon: 'speaker', group: 'v1' },
  { id: 'hablar', path: '/hablar', label: 'Hablar', icon: 'mic', group: 'v1' },
  { id: 'personalidad', path: '/personalidad', label: 'Personalidad y horarios', icon: 'heart', group: 'v2' },
  { id: 'dispositivo', path: '/dispositivo', label: 'Dispositivo', icon: 'sliders', group: 'v2' },
  { id: 'wifi', path: '/wifi', label: 'Redes WiFi', icon: 'wifi', group: 'v2' },
];

export function parseHash(hash) {
  let text = String(hash ?? '').replace(/^#/, '');
  if (!text.startsWith('/')) text = `/${text}`;
  const [pathPart, query = ''] = text.split('?');
  const path = pathPart.replace(/\/+$/, '') || '/';
  const params = Object.fromEntries(new URLSearchParams(query));
  return { path, params };
}

export function findRoute(path) {
  return ROUTES.find((r) => r.path === path) ?? null;
}

export function buildHash(path, params = {}) {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ''),
  ).toString();
  return `#${path}${query ? `?${query}` : ''}`;
}
