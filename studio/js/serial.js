// Web Serial: soporte del navegador, el monitor de la consola y el "hub" que
// reparte el puerto entre la consola y el instalador (un puerto sólo lo
// puede tener abierto uno a la vez).

import { timeOfDay } from './format.js';

// ---------------------------------------------------------------- navegador

export function detectBrowser({ userAgent = '', userAgentData = null } = {}) {
  const ua = String(userAgent);
  const brands = (userAgentData?.brands || []).map((b) => b.brand);
  const ios = /iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && /Mobile/.test(ua));
  const mobile = Boolean(userAgentData?.mobile) || ios || /Android|Mobile/i.test(ua);
  let name = 'otro';
  if (brands.includes('Microsoft Edge') || /Edg\//.test(ua)) name = 'Edge';
  else if (brands.includes('Opera') || /OPR\//.test(ua)) name = 'Opera';
  else if (/Firefox\/|FxiOS\//.test(ua)) name = 'Firefox';
  else if (brands.includes('Google Chrome') || /Chrome\/|CriOS\//.test(ua)) name = 'Chrome';
  else if (/Safari\//.test(ua)) name = 'Safari';
  return { name, mobile, ios };
}

/**
 * ¿Se puede usar Web Serial acá? Devuelve {ok, reason, message, browser}.
 * Se decide por la API (no por el nombre del navegador); el nombre sólo
 * sirve para que el mensaje sea más claro.
 */
export function serialSupport({ nav = globalThis.navigator, secure = globalThis.isSecureContext } = {}) {
  const browser = detectBrowser({ userAgent: nav?.userAgent, userAgentData: nav?.userAgentData });
  if (secure === false) {
    return {
      ok: false,
      reason: 'insecure',
      browser,
      message: 'El acceso al USB sólo funciona en páginas seguras (https://) o en localhost. Entrá al Studio con https.',
    };
  }
  if (nav?.serial && typeof nav.serial.requestPort === 'function') {
    return { ok: true, reason: null, browser, message: '' };
  }
  let message;
  if (browser.ios) {
    message = 'En iPhone y iPad ningún navegador puede usar el puerto USB. Abrí el Studio en una compu con Chrome o Edge.';
  } else if (browser.mobile) {
    message = 'Desde el celular no se puede usar el puerto USB. Abrí el Studio en una compu con Chrome o Edge.';
  } else if (browser.name === 'Chrome' || browser.name === 'Edge' || browser.name === 'Opera') {
    message = `Tu ${browser.name} no tiene Web Serial: puede ser una versión vieja o que esté bloqueado por la organización. Actualizalo o probá con otro navegador.`;
  } else if (browser.name === 'Firefox' || browser.name === 'Safari') {
    message = `${browser.name} no puede usar el puerto USB (Web Serial). Abrí el Studio en Chrome o Edge, en una compu.`;
  } else {
    message = 'Este navegador no puede usar el puerto USB (Web Serial). Abrí el Studio en Chrome o Edge, en una compu.';
  }
  return { ok: false, reason: 'unsupported', browser, message };
}

/** El usuario cerró el selector de puertos sin elegir: no es un error. */
export function isUserCancel(err) {
  return err?.name === 'NotFoundError' || err?.name === 'AbortError';
}

export function describeOpenError(err) {
  if (err?.name === 'InvalidStateError') {
    return 'Ese puerto ya está abierto en esta página. Cerrá la consola o esperá a que termine el instalador.';
  }
  if (err?.name === 'NetworkError') {
    return 'No pude abrir el puerto. Puede que otro programa lo esté usando (otro monitor serie, el IDE de Arduino, VS Code u otra pestaña): cerralo y probá de nuevo.';
  }
  if (err?.name === 'SecurityError') {
    return 'El navegador no dio permiso para usar ese puerto.';
  }
  return `No pude abrir el puerto: ${err?.message || err}`;
}

// ---------------------------------------------------------------- líneas

/** Corta un flujo de texto en líneas (\n, \r\n o \r solo), aunque lleguen partidas. */
export class LineSplitter {
  constructor() {
    this.buffer = '';
    this.pendingCR = false;
  }

  push(text) {
    let chunk = String(text);
    if (this.pendingCR && chunk.startsWith('\n')) chunk = chunk.slice(1);
    this.pendingCR = false;
    const all = this.buffer + chunk;
    const parts = all.split(/\r\n|\n|\r/);
    this.buffer = parts.pop();
    if (all.endsWith('\r')) this.pendingCR = true;
    return parts;
  }

  get partial() {
    return this.buffer;
  }

  flush() {
    const rest = this.buffer;
    this.buffer = '';
    return rest;
  }
}

// eslint-disable-next-line no-control-regex
const ANSI_RE = /\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]/g;
// eslint-disable-next-line no-control-regex
const CONTROL_RE = /[\x00-\x08\x0b-\x1f\x7f]/g;

export function cleanLine(text) {
  return String(text).replace(ANSI_RE, '').replace(CONTROL_RE, '');
}

// La línea que configura el relay de Claude Code (docs/relay.md) lleva la clave
// del broker y la clave HMAC: nunca se muestra ni se guarda entera, tampoco el
// eco que devuelve la placa. El JSON en base64 siempre empieza con "eyJ" ('{"'),
// pero el eco puede llegar en pedazos (un \r suelto, el redibujado de la
// consola, el pedazo que se muestra a los 300 ms): por eso también se oculta
// cualquier pedazo de 8 o más caracteres de un base64 que se mandó (`sent`) y
// cualquier tira larga que parezca base64 (mayúsculas, minúsculas y números).
const SECRET_COMMAND_RE = /(clawdin-relay-config)\s+\S+/g;
const SECRET_BASE64_RE = /eyJ[A-Za-z0-9+/=]{20,}/g;
const BASE64_RUN_RE = /[A-Za-z0-9+/=]{8,}/g;
const FRAGMENT = 8;

function looksLikeBase64(run) {
  return run.length >= 24 && /[A-Z]/.test(run) && /[a-z]/.test(run) && /[0-9]/.test(run);
}

function isFragmentOf(run, secrets) {
  for (const secret of secrets) {
    for (let i = 0; i + FRAGMENT <= run.length; i++) {
      if (secret.includes(run.slice(i, i + FRAGMENT))) return true;
    }
  }
  return false;
}

export function maskSecrets(text, sent = []) {
  return String(text)
    .replace(SECRET_COMMAND_RE, '$1 (oculto)')
    .replace(SECRET_BASE64_RE, '(oculto)')
    .replace(BASE64_RUN_RE, (run) => (looksLikeBase64(run) || isFragmentOf(run, sent) ? '(oculto)' : run));
}

// Lo que se manda a mano: además, cualquier tira de 32 o más caracteres
// hexadecimales (una clave HMAC, el token del Studio de `openssl rand -hex 32`)
// que alguien pegó por error. En lo que escribe la placa no, para no tapar
// hashes que sirven.
const LONG_HEX_RE = /[0-9A-Fa-f]{32,}/g;

export function maskSent(text) {
  return maskSecrets(text).replace(LONG_HEX_RE, '(oculto)');
}

/** El base64 de una línea "clawdin-relay-config <base64>", o null. */
export function secretOf(line) {
  const m = /clawdin-relay-config\s+(\S+)/.exec(String(line));
  return m ? m[1] : null;
}

/** Nivel de un log de ESP-IDF ("E (1234) tag: ...") o de un cuelgue. */
export function logLevel(text) {
  const m = /^([EWIDV]) \((?:\d+|[\d:.]+)\)/.exec(text);
  if (m) return m[1];
  if (/Guru Meditation|abort\(\) was called|^Backtrace:|assert failed|Brownout detector/i.test(text)) return 'E';
  return '';
}

// ---------------------------------------------------------------- monitor

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Monitor serie: abre el puerto, lee, corta en líneas y avisa a quien se
 * suscriba. Guarda las últimas `maxLines` líneas para poder bajarlas.
 *
 * Eventos: {type:'state'}, {type:'lines', lines}, {type:'clear'}.
 */
export class SerialMonitor {
  constructor({ maxLines = 20000, now = () => new Date(), idleFlushMs = 300 } = {}) {
    this.maxLines = maxLines;
    this.now = now;
    this.idleFlushMs = idleFlushMs;
    // Lo secreto que se mandó a la placa: sólo en memoria, para ocultar su eco.
    this.sentSecrets = [];
    this.lines = [];
    this.pendingLines = [];
    this.paused = false;
    this.state = 'idle'; // idle | opening | open | closing
    this.port = null;
    this.baudRate = 115200;
    this.error = null;
    this.listeners = new Set();
    this.splitter = new LineSplitter();
    this.reader = null;
    this.keepReading = false;
    this.loop = null;
    this.idleTimer = null;
  }

  subscribe(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  _emit(event) {
    for (const listener of this.listeners) {
      try {
        listener(event);
      } catch (err) {
        console.error(err);
      }
    }
  }

  _setState(state) {
    this.state = state;
    this._emit({ type: 'state', state });
  }

  get isOpen() {
    return this.state === 'open';
  }

  async open(port, { baudRate = 115200 } = {}) {
    if (this.state !== 'idle') await this.close();
    this.error = null;
    this._setState('opening');
    try {
      await port.open({ baudRate, bufferSize: 64 * 1024 });
    } catch (err) {
      this.error = describeOpenError(err);
      this._setState('idle');
      throw err;
    }
    this.port = port;
    this.baudRate = baudRate;
    this.keepReading = true;
    this.splitter = new LineSplitter();
    this._setState('open');
    this.system(`Conectado a ${baudRate} baudios.`);
    this.loop = this._readLoop();
  }

  async _readLoop() {
    const decoder = new TextDecoder('utf-8');
    try {
      while (this.keepReading && this.port?.readable) {
        const reader = this.port.readable.getReader();
        this.reader = reader;
        let finished = false;
        try {
          for (;;) {
            const { value, done } = await reader.read();
            if (done) {
              finished = true;
              break;
            }
            if (value?.length) this._ingest(decoder.decode(value, { stream: true }));
          }
        } catch (err) {
          // Errores de trama o de buffer no cortan la conexión: se sigue con otro reader.
          if (this.keepReading) this.system(`Error de lectura: ${err?.message || err}`, 'W');
        } finally {
          this.reader = null;
          try {
            reader.releaseLock();
          } catch {
            // ya estaba liberado
          }
        }
        if (finished) break;
      }
    } finally {
      const tail = decoder.decode();
      if (tail) this._ingest(tail);
      this.flushPartial();
      if (this.keepReading) {
        // Terminó sin que nadie lo cierre: se desenchufó o se reinició la placa.
        this.keepReading = false;
        this.system('Se cortó la conexión con la placa (¿se desenchufó o se reinició?).', 'W');
        try {
          await this.port?.close();
        } catch {
          // ya estaba cerrado
        }
        this.port = null;
        this._setState('idle');
      }
    }
  }

  async close() {
    if (this.state === 'idle') return;
    const wasOpen = this.state === 'open';
    this._setState('closing');
    this.keepReading = false;
    clearTimeout(this.idleTimer);
    try {
      await this.reader?.cancel();
    } catch {
      // nada
    }
    try {
      await this.loop;
    } catch {
      // nada
    }
    try {
      await this.port?.close();
    } catch {
      // nada
    }
    this.port = null;
    this.loop = null;
    this._setState('idle');
    if (wasOpen) this.system('Desconectado.');
  }

  /**
   * Manda una línea a la consola de Clawdin (por ejemplo, la configuración del
   * relay). Termina en \r\n: la placa acepta los dos finales.
   */
  async writeLine(text) {
    if (this.state !== 'open' || !this.port?.writable) throw new Error('La consola no está conectada.');
    const line = String(text).replace(/[\r\n]+/g, ' ').trim();
    if (!line) return false;
    const secret = secretOf(line);
    if (secret && !this.sentSecrets.includes(secret)) this.sentSecrets.push(secret);
    const writer = this.port.writable.getWriter();
    try {
      await writer.write(new TextEncoder().encode(`${line}\r\n`));
    } finally {
      writer.releaseLock();
    }
    this.system(`Mandado: ${maskSent(line)}`);
    return true;
  }

  /** Reinicia la placa con la línea RTS (EN), sin entrar al modo descarga. */
  async resetBoard() {
    if (!this.port?.setSignals) return false;
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: true });
    await sleep(120);
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: false });
    this.system('Reinicio enviado.');
    return true;
  }

  _ingest(text) {
    const lines = this.splitter.push(text);
    if (lines.length) this._addLines(lines);
    clearTimeout(this.idleTimer);
    if (this.splitter.partial && this.idleFlushMs > 0) {
      this.idleTimer = setTimeout(() => this.flushPartial(), this.idleFlushMs);
    }
  }

  /** Muestra lo que quedó sin salto de línea (por ejemplo, un prompt). */
  flushPartial() {
    clearTimeout(this.idleTimer);
    const rest = this.splitter.flush();
    if (rest) this._addLines([rest]);
  }

  _addLines(texts, level = null) {
    const time = this.now();
    const entries = texts.map((text) => {
      const clean = maskSecrets(cleanLine(text), this.sentSecrets);
      return { text: clean, level: level ?? logLevel(clean), time };
    });
    this.lines.push(...entries);
    if (this.lines.length > this.maxLines) this.lines.splice(0, this.lines.length - this.maxLines);
    if (this.paused) {
      this.pendingLines.push(...entries);
      if (this.pendingLines.length > this.maxLines) {
        this.pendingLines.splice(0, this.pendingLines.length - this.maxLines);
      }
      this._emit({ type: 'pending', count: this.pendingLines.length });
    } else {
      this._emit({ type: 'lines', lines: entries });
    }
  }

  /** Mensaje del Studio (no de la placa). `level` 'S' por defecto, o 'W'/'E'. */
  system(text, level = 'S') {
    this._addLines([text], level);
  }

  pause() {
    if (this.paused) return;
    this.paused = true;
    this._emit({ type: 'paused', paused: true });
  }

  resume() {
    if (!this.paused) return;
    this.paused = false;
    const pending = this.pendingLines;
    this.pendingLines = [];
    this._emit({ type: 'paused', paused: false });
    if (pending.length) this._emit({ type: 'lines', lines: pending });
  }

  clear() {
    this.lines = [];
    this.pendingLines = [];
    this._emit({ type: 'clear' });
  }

  toText({ timestamps = true } = {}) {
    const out = this.lines.map((line) => {
      const stamp = timestamps ? `[${timeOfDay(line.time)}] ` : '';
      const text = line.level === 'S' ? `-- ${line.text}` : line.text;
      return stamp + text;
    });
    return out.length ? `${out.join('\n')}\n` : '';
  }
}

// ---------------------------------------------------------------- hub

export function createSerialHub({ nav = globalThis.navigator, monitor = new SerialMonitor() } = {}) {
  let lastPort = null;
  return {
    monitor,
    get lastPort() {
      return lastPort;
    },
    support(options = {}) {
      return serialSupport({ nav, ...options });
    },
    /** Abre el selector de puertos del navegador (necesita un clic del usuario). */
    async requestPort() {
      const port = await nav.serial.requestPort();
      lastPort = port;
      return port;
    },
    rememberPort(port) {
      lastPort = port;
    },
    /** Cierra la consola si tenía el puerto. Devuelve true si estaba abierta. */
    async releasePort() {
      if (monitor.state === 'idle') return false;
      await monitor.close();
      return true;
    },
  };
}
