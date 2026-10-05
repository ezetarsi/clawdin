// Token del Studio. Vive en sessionStorage: se borra al cerrar la pestaña y
// nunca va en la URL. Si el navegador no deja usar sessionStorage (ventana
// privada, almacenamiento bloqueado), queda sólo en memoria.

const KEY = 'clawdin-studio-token';

function memoryStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

/** sessionStorage si se puede usar; si no, uno en memoria. */
export function safeSessionStorage(win = globalThis) {
  try {
    const storage = win.sessionStorage;
    const probe = '__clawdin_probe__';
    storage.setItem(probe, '1');
    storage.removeItem(probe);
    return storage;
  } catch {
    return memoryStorage();
  }
}

/** Saca espacios, saltos de línea y un "Bearer " pegado de más. */
export function normalizeToken(input) {
  let token = String(input ?? '').trim();
  token = token.replace(/^bearer\s+/i, '').trim();
  return token;
}

/** Un token que se puede mandar en un encabezado HTTP sin romperlo. */
export function isPlausibleToken(token) {
  return typeof token === 'string' && token.length >= 8 && token.length <= 4096 && /^[\x21-\x7e]+$/.test(token);
}

export function createTokenStore(storage = safeSessionStorage()) {
  let memory = null;
  return {
    get() {
      try {
        return storage.getItem(KEY) || memory;
      } catch {
        return memory;
      }
    },
    set(token) {
      memory = token;
      try {
        storage.setItem(KEY, token);
      } catch {
        // queda en memoria
      }
    },
    clear() {
      memory = null;
      try {
        storage.removeItem(KEY);
      } catch {
        // nada que borrar
      }
    },
  };
}
