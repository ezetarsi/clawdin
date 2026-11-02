// Cliente de la API del Studio (base /api, JSON, token Bearer).
//
// Contrato (lo implementa el servidor):
//   GET  /api/health                      sin token
//   GET  /api/settings                    -> {voice_preset, personality, device_name, ...}
//   PUT  /api/settings  {voice_preset, personality: {tone, talk}, device_name}
//   GET  /api/device                      -> estado del aparato (ver normalizeDevice)
//   PUT  /api/device    {volume, brightness, drama_mode, night: {enabled, start, end}}
//   POST /api/device/reboot {cancel?}
//   POST /api/device/wifi   {op: 'add', ssid, password} | {op: 'remove', ssid} | {op: 'cancel', id}
//   GET  /api/voices                      -> [{id, label, description, sample_url}]
//   GET  /api/firmware/versions           -> [{version, date, changelog, size, sha256,
//                                              manifest_url, ota_url, is_ota_target,
//                                              board, build, ota_check_url}]
//   POST /api/firmware/upload             multipart (ver UPLOAD_FIELDS)
//   GET  /api/firmware/ota-target         -> {version, ..., expected_ota_url}
//   POST /api/firmware/ota-target {version}
//   POST /api/voice/ticket                -> {ticket, expires_in, path, max_seconds, idle_seconds}
//   GET  /api/voice/ws?ticket=...         WebSocket de Hablar (ver talk.js)
//
// El token sólo viaja a /api (misma página). Las URLs de /files/... que
// devuelve la API (manifiestos, binarios, muestras) se piden sin token.

export const UPLOAD_FIELDS = Object.freeze({
  merged: 'merged', // imagen completa para grabar en 0x0 (merged-binary.bin)
  app: 'app', // la app sola para el OTA (xiaozhi.bin)
  versionJson: 'version_json', // version.json del build
});

const STATUS_MESSAGES = {
  0: 'No pude conectar con el servidor. ¿Está prendido y hay internet?',
  400: 'El servidor rechazó el pedido.',
  401: 'La sesión no es válida: volvé a entrar con el token.',
  403: 'El servidor no deja hacer eso.',
  404: 'El servidor no tiene eso (404).',
  409: 'Hay un conflicto con lo que ya está en el servidor.',
  413: 'El archivo es más grande de lo que acepta el servidor.',
  415: 'El servidor no acepta ese tipo de archivo.',
  422: 'El servidor no aceptó los datos.',
  429: 'Demasiados pedidos seguidos. Esperá un ratito y probá de nuevo.',
  500: 'El servidor tuvo un problema.',
  502: 'El servidor no responde (502).',
  503: 'El servidor no está disponible ahora (503).',
  504: 'El servidor tardó demasiado en contestar (504).',
};

export class ApiError extends Error {
  constructor(message, { status = 0, code = 'http', detail = null, body = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.body = body;
  }
}

function defaultMessage(status) {
  if (STATUS_MESSAGES[status]) return STATUS_MESSAGES[status];
  if (status >= 500) return STATUS_MESSAGES[500];
  return `El servidor contestó con un error (${status}).`;
}

/** El mensaje que mandó el servidor, si hay uno legible. */
export function messageFromBody(body) {
  if (!body) return null;
  if (typeof body === 'string') {
    const text = body.trim();
    return text && text.length <= 300 && !text.startsWith('<') ? text : null;
  }
  if (typeof body !== 'object') return null;
  for (const key of ['message', 'error', 'detail', 'msg']) {
    const value = body[key];
    if (typeof value === 'string' && value.trim()) return value.trim();
    if (value && typeof value === 'object' && typeof value.message === 'string') return value.message;
  }
  return null;
}

function parseBody(text, contentType) {
  if (!text) return null;
  const looksJson = /json/i.test(contentType || '') || /^[[{]/.test(text.trim());
  if (!looksJson) return text;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** Acepta una lista o un objeto que la trae adentro ({voices: [...]}). */
export function asList(data, key) {
  if (Array.isArray(data)) return data;
  if (data && typeof data === 'object' && Array.isArray(data[key])) return data[key];
  throw new ApiError('El servidor devolvió algo que no esperaba.', { code: 'bad_response', body: data });
}

export function normalizeVoice(item) {
  const id = String(item?.id ?? '').trim();
  return {
    id,
    label: String(item?.label || id),
    description: String(item?.description ?? ''),
    sample_url: typeof item?.sample_url === 'string' ? item.sample_url : null,
  };
}

export function normalizeVersion(item) {
  const size = Number(item?.size);
  const text = (value) => (typeof value === 'string' && value.trim() ? value.trim() : null);
  return {
    version: String(item?.version ?? '').trim(),
    date: item?.date ?? null,
    changelog: item?.changelog ?? '',
    size: Number.isFinite(size) ? size : null,
    sha256: typeof item?.sha256 === 'string' ? item.sha256 : '',
    manifest_url: typeof item?.manifest_url === 'string' ? item.manifest_url : null,
    ota_url: typeof item?.ota_url === 'string' ? item.ota_url : null,
    is_ota_target: item?.is_ota_target === true,
    board: typeof item?.board === 'string' ? item.board : null,
    // La variante con la que se compiló (build.variant de version.json).
    variant: text(item?.build?.variant),
    // A dónde le pregunta este firmware por actualizaciones (CONFIG_OTA_URL).
    ota_check_url: text(item?.ota_check_url),
  };
}

const DEVICE_SETTINGS = ['volume', 'brightness', 'drama_mode', 'night'];

function percentOrNull(value) {
  return typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.min(100, Math.round(value))) : null;
}

function nightOrNull(value) {
  if (!value || typeof value !== 'object') return null;
  const hour = (h) => (Number.isInteger(h) && h >= 0 && h <= 23 ? h : null);
  const start = hour(value.start);
  const end = hour(value.end);
  if (start === null || end === null) return null;
  return { enabled: value.enabled !== false && start !== end, start, end };
}

function deviceValue(key, value) {
  if (key === 'volume' || key === 'brightness') return percentOrNull(value);
  if (key === 'drama_mode') return typeof value === 'boolean' ? value : null;
  return nightOrNull(value);
}

/**
 * El estado del aparato tal como lo contó la última vez que se conectó, más lo
 * que se pidió desde el Studio y todavía no se aplicó (`pending`).
 */
export function normalizeDevice(data) {
  const d = data && typeof data === 'object' && !Array.isArray(data) ? data : {};
  const text = (value) => (typeof value === 'string' && value.trim() ? value : null);
  const settings = {};
  const reported = {};
  for (const key of DEVICE_SETTINGS) {
    settings[key] = deviceValue(key, d.settings?.[key]);
    reported[key] = deviceValue(key, d.reported?.[key]);
  }
  const wifi = d.wifi && typeof d.wifi === 'object' ? d.wifi : {};
  const errors = d.errors && typeof d.errors === 'object' ? d.errors : {};
  const battery = d.battery && typeof d.battery === 'object' ? d.battery : null;
  const offset = typeof d.timezone_offset === 'number' && Number.isFinite(d.timezone_offset) ? d.timezone_offset : null;
  return {
    // Le preguntó al servidor hace menos de 40 s: lo que se guarda le llega al toque.
    online: d.online === true,
    last_poll: text(d.last_poll),
    last_seen: text(d.last_seen),
    device_id: text(d.device_id),
    firmware_version: text(d.firmware_version),
    battery: battery && percentOrNull(battery.level) !== null ? { level: percentOrNull(battery.level), charging: battery.charging === true } : null,
    timezone_offset: offset,
    settings,
    reported,
    pending: Array.isArray(d.pending) ? d.pending.filter((k) => typeof k === 'string') : [],
    errors: Object.fromEntries(Object.entries(errors).filter(([, v]) => typeof v === 'string')),
    missing_tools: Array.isArray(d.missing_tools) ? d.missing_tools.filter((t) => typeof t === 'string') : [],
    wifi: {
      current: text(wifi.current),
      signal: text(wifi.signal),
      saved: Array.isArray(wifi.saved) ? wifi.saved.filter((s) => typeof s === 'string') : null,
      pending: Array.isArray(wifi.pending)
        ? wifi.pending
          .filter((op) => op && Number.isInteger(op.id) && (op.op === 'add' || op.op === 'remove') && typeof op.ssid === 'string')
          .map((op) => ({ id: op.id, op: op.op, ssid: op.ssid }))
        : [],
    },
    limits: {
      ssid_bytes: Number.isInteger(d.limits?.ssid_bytes) ? d.limits.ssid_bytes : 32,
      password_min: Number.isInteger(d.limits?.password_min) ? d.limits.password_min : 8,
      password_max: Number.isInteger(d.limits?.password_max) ? d.limits.password_max : 64,
    },
  };
}

function abortError() {
  try {
    return new DOMException('Cancelado', 'AbortError');
  } catch {
    const err = new Error('Cancelado');
    err.name = 'AbortError';
    return err;
  }
}

export function createApi({
  baseUrl = '/api',
  fetch: fetchFn = globalThis.fetch?.bind(globalThis),
  XMLHttpRequest: Xhr = globalThis.XMLHttpRequest,
  getToken = () => null,
  onUnauthorized = () => {},
} = {}) {
  const base = String(baseUrl).replace(/\/+$/, '');
  const url = (path) => `${base}${path}`;

  function buildHeaders({ auth, token, json }) {
    const headers = { Accept: 'application/json' };
    if (auth) {
      const value = token ?? getToken();
      if (value) headers.Authorization = `Bearer ${value}`;
    }
    if (json) headers['Content-Type'] = 'application/json';
    return headers;
  }

  function finish(status, text, contentType, { handle401 = true } = {}) {
    const body = parseBody(text, contentType);
    if (status >= 200 && status < 300) return body;
    if (status === 401) {
      if (handle401) onUnauthorized();
      throw new ApiError(defaultMessage(401), { status, code: 'unauthorized', body });
    }
    const detail = messageFromBody(body);
    throw new ApiError(defaultMessage(status), { status, code: 'http', detail, body });
  }

  async function request(method, path, { auth = true, token, json, body, signal, handle401 = true } = {}) {
    if (!fetchFn) throw new ApiError('Este navegador no puede hacer pedidos (falta fetch).', { code: 'network' });
    const init = {
      method,
      headers: buildHeaders({ auth, token, json: json !== undefined }),
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
    };
    if (json !== undefined) init.body = JSON.stringify(json);
    else if (body !== undefined) init.body = body;
    let res;
    try {
      res = await fetchFn(url(path), init);
    } catch (err) {
      if (err?.name === 'AbortError') throw err;
      throw new ApiError(defaultMessage(0), { status: 0, code: 'network', detail: err?.message ?? null });
    }
    const text = await res.text().catch(() => '');
    return finish(res.status, text, res.headers?.get?.('content-type'), { handle401 });
  }

  function sendWithXhr(path, formData, { onProgress, signal } = {}) {
    return new Promise((resolve, reject) => {
      const xhr = new Xhr();
      xhr.open('POST', url(path));
      const headers = buildHeaders({ auth: true, json: false });
      for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value);
      if (xhr.upload && onProgress) {
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total, event.loaded, event.total);
        };
      }
      xhr.onload = () => {
        try {
          resolve(finish(xhr.status, xhr.responseText, xhr.getResponseHeader('Content-Type')));
        } catch (err) {
          reject(err);
        }
      };
      xhr.onerror = () => reject(new ApiError(defaultMessage(0), { status: 0, code: 'network' }));
      xhr.ontimeout = () => reject(new ApiError(defaultMessage(504), { status: 0, code: 'network' }));
      xhr.onabort = () => reject(abortError());
      if (signal) {
        if (signal.aborted) {
          reject(abortError());
          return;
        }
        signal.addEventListener('abort', () => xhr.abort(), { once: true });
      }
      xhr.send(formData);
    });
  }

  return {
    baseUrl: base,

    health: ({ signal } = {}) => request('GET', '/health', { auth: false, signal }),

    /** true si el token sirve, false si el servidor lo rechaza (401). */
    async verifyToken(token, { signal } = {}) {
      try {
        await request('GET', '/settings', { token, signal, handle401: false });
        return true;
      } catch (err) {
        if (err instanceof ApiError && err.code === 'unauthorized') return false;
        throw err;
      }
    },

    async getSettings({ signal } = {}) {
      const data = await request('GET', '/settings', { signal });
      return data && typeof data === 'object' && !Array.isArray(data) ? data : {};
    },

    saveSettings: (settings, { signal } = {}) => request('PUT', '/settings', { json: settings, signal }),

    async getDevice({ signal } = {}) {
      return normalizeDevice(await request('GET', '/device', { signal }));
    },

    /** Guarda ajustes del aparato: se aplican la próxima vez que Clawdin se conecta. */
    async saveDevice(changes, { signal } = {}) {
      return normalizeDevice(await request('PUT', '/device', { json: changes, signal }));
    },

    async rebootDevice({ cancel = false, signal } = {}) {
      return normalizeDevice(await request('POST', '/device/reboot', { json: cancel ? { cancel: true } : {}, signal }));
    },

    /** {op: 'add', ssid, password} | {op: 'remove', ssid} | {op: 'cancel', id}. */
    async changeWifi(change, { signal } = {}) {
      return normalizeDevice(await request('POST', '/device/wifi', { json: change, signal }));
    },

    async listVoices({ signal } = {}) {
      const data = await request('GET', '/voices', { signal });
      return asList(data, 'voices').map(normalizeVoice).filter((v) => v.id);
    },

    async listFirmwareVersions({ signal } = {}) {
      const data = await request('GET', '/firmware/versions', { signal });
      return asList(data, 'versions').map(normalizeVersion).filter((v) => v.version);
    },

    /** El destino del OTA y la URL de OTA que tiene que traer el firmware ({expected_ota_url}). */
    async getOtaTarget({ signal } = {}) {
      const data = await request('GET', '/firmware/ota-target', { signal });
      const target = data && typeof data === 'object' && !Array.isArray(data) ? data : {};
      const expected = typeof target.expected_ota_url === 'string' && target.expected_ota_url ? target.expected_ota_url : null;
      return { ...target, expected_ota_url: expected };
    },

    setOtaTarget: (version, { board, signal } = {}) =>
      request('POST', '/firmware/ota-target', { json: board ? { version, board } : { version }, signal }),

    /**
     * Sube un build: {merged, app, versionJson} son File o Blob. Con
     * XMLHttpRequest (navegador) informa el avance de la subida.
     */
    uploadFirmware({ merged, app, versionJson }, { onProgress, signal } = {}) {
      const form = new FormData();
      form.append(UPLOAD_FIELDS.merged, merged, merged?.name || 'merged-binary.bin');
      form.append(UPLOAD_FIELDS.app, app, app?.name || 'xiaozhi.bin');
      form.append(UPLOAD_FIELDS.versionJson, versionJson, versionJson?.name || 'version.json');
      if (Xhr) return sendWithXhr('/firmware/upload', form, { onProgress, signal });
      return request('POST', '/firmware/upload', { body: form, signal });
    },

    /** Ticket de un solo uso (30 s) para abrir el WebSocket de Hablar: {ticket, expires_in, ...}. */
    async voiceTicket({ signal } = {}) {
      const data = await request('POST', '/voice/ticket', { signal });
      if (!data || typeof data.ticket !== 'string' || !data.ticket) {
        throw new ApiError('El servidor devolvió algo que no esperaba.', { code: 'bad_response', body: data });
      }
      return data;
    },
  };
}
