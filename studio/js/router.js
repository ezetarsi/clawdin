// Rutas por hash (#/firmware?version=1.2.0): funcionan con cualquier servidor
// de archivos estáticos, sin reglas de reescritura.

export const ROUTES = [
  { id: 'inicio', path: '/', label: 'Inicio', icon: 'home' },
  { id: 'firmware', path: '/firmware', label: 'Firmware', icon: 'chip' },
  { id: 'consola', path: '/consola', label: 'Consola', icon: 'terminal' },
  { id: 'actualizaciones', path: '/actualizaciones', label: 'Actualizaciones', icon: 'download' },
  { id: 'voz', path: '/voz', label: 'Voz', icon: 'speaker' },
  { id: 'hablar', path: '/hablar', label: 'Hablar', icon: 'mic' },
  { id: 'personalidad', path: '/personalidad', label: 'Personalidad y horarios', icon: 'heart' },
  { id: 'dispositivo', path: '/dispositivo', label: 'Dispositivo', icon: 'sliders' },
  { id: 'wifi', path: '/wifi', label: 'Redes WiFi', icon: 'wifi' },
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
