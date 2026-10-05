// Hablar en el servidor de desarrollo: POST /api/voice/ticket y un WebSocket de
// mentira en /api/voice/ws que contesta como xiaozhi (hello, stt, llm, tts) con
// textos y sin audio. Sirve para probar la interfaz de la sección Hablar sin el
// server de voz ni claves. NO es el puente de verdad (ese es
// server/clawdin/studio_api/voice_bridge.py).
//
// Node no trae un servidor de WebSocket: acá va lo mínimo del RFC 6455 (saludo,
// tramas de texto, binarias, ping y cierre). Sin dependencias y sin efectos al importarse.

import { createHash, randomBytes } from 'node:crypto';

const GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11';
export const TICKET_TTL_MS = 30_000;
export const MAX_SECONDS = 600;
export const IDLE_SECONDS = 120;
const EMOTIONS = ['happy', 'laughing', 'thinking', 'surprised', 'loving', 'confused'];

// ---------------------------------------------------------------- tramas

function encodeFrame(opcode, payload = Buffer.alloc(0)) {
  const length = payload.length;
  let header;
  if (length < 126) {
    header = Buffer.from([0x80 | opcode, length]);
  } else if (length < 65536) {
    header = Buffer.alloc(4);
    header[0] = 0x80 | opcode;
    header[1] = 126;
    header.writeUInt16BE(length, 2);
  } else {
    header = Buffer.alloc(10);
    header[0] = 0x80 | opcode;
    header[1] = 127;
    header.writeBigUInt64BE(BigInt(length), 2);
  }
  return Buffer.concat([header, payload]);
}

/** Saca las tramas completas de `buffer`: {frames: [{fin, opcode, payload}], rest}. */
export function decodeFrames(buffer) {
  const frames = [];
  let offset = 0;
  while (buffer.length - offset >= 2) {
    const b0 = buffer[offset];
    const b1 = buffer[offset + 1];
    let length = b1 & 0x7f;
    let pos = offset + 2;
    if (length === 126) {
      if (buffer.length < pos + 2) break;
      length = buffer.readUInt16BE(pos);
      pos += 2;
    } else if (length === 127) {
      if (buffer.length < pos + 8) break;
      length = Number(buffer.readBigUInt64BE(pos));
      pos += 8;
    }
    const masked = (b1 & 0x80) !== 0;
    const mask = masked ? buffer.subarray(pos, pos + 4) : null;
    if (masked) pos += 4;
    if (buffer.length < pos + length) break;
    const payload = Buffer.from(buffer.subarray(pos, pos + length));
    if (mask) for (let i = 0; i < payload.length; i++) payload[i] ^= mask[i % 4];
    frames.push({ fin: (b0 & 0x80) !== 0, opcode: b0 & 0x0f, payload });
    offset = pos + length;
  }
  return { frames, rest: buffer.subarray(offset) };
}

class MiniSocket {
  constructor(socket, { onText, onBinary, onClose }) {
    this.socket = socket;
    this.buffer = Buffer.alloc(0);
    this.parts = [];
    this.partOpcode = 0;
    this.closed = false;
    this.handlers = { onText, onBinary, onClose };
    socket.on('data', (chunk) => this.onData(chunk));
    socket.on('close', () => this.finish(1006));
    socket.on('error', () => this.finish(1006));
  }

  onData(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    const { frames, rest } = decodeFrames(this.buffer);
    this.buffer = Buffer.from(rest);
    for (const frame of frames) this.onFrame(frame);
  }

  onFrame({ fin, opcode, payload }) {
    if (opcode === 0x8) {
      const code = payload.length >= 2 ? payload.readUInt16BE(0) : 1005;
      this.close(code === 1005 ? 1000 : code);
      return;
    }
    if (opcode === 0x9) {
      this.write(0xa, payload);
      return;
    }
    if (opcode === 0xa) return;
    if (opcode === 0x1 || opcode === 0x2) {
      this.partOpcode = opcode;
      this.parts = [];
    }
    this.parts.push(payload);
    if (!fin) return;
    const data = Buffer.concat(this.parts);
    this.parts = [];
    if (this.partOpcode === 0x1) this.handlers.onText?.(data.toString('utf8'));
    else this.handlers.onBinary?.(data);
  }

  write(opcode, payload) {
    if (this.closed || this.socket.destroyed) return;
    this.socket.write(encodeFrame(opcode, payload));
  }

  sendText(text) {
    this.write(0x1, Buffer.from(text, 'utf8'));
  }

  sendJson(value) {
    this.sendText(JSON.stringify(value));
  }

  close(code = 1000, reason = '') {
    if (this.closed) return;
    const payload = Buffer.alloc(2 + Buffer.byteLength(reason));
    payload.writeUInt16BE(code, 0);
    payload.write(reason, 2);
    this.write(0x8, payload);
    this.socket.end();
    this.finish(code);
  }

  finish(code) {
    if (this.closed) return;
    this.closed = true;
    this.handlers.onClose?.(code);
  }
}

// ---------------------------------------------------------------- el Clawdin de mentira

/**
 * Tickets y WebSocket de mentira. `authorized(req)` dice si el pedido trae el token
 * del Studio. Devuelve {handleTicket(req, res, sendJson), handleUpgrade(req, socket)}.
 */
export function createDevVoice({ authorized, log = () => {}, now = () => Date.now(), replyDelayMs = 400, sentenceMs = 1500 } = {}) {
  const tickets = new Map(); // ticket -> vence
  let active = null;
  let turn = 0;

  function handleTicket(req, res, sendJson) {
    if (!authorized(req)) return sendJson(res, 401, { error: 'Falta el token o no es válido.' });
    if (req.method !== 'POST') return sendJson(res, 404, { error: 'No existe.' });
    if (active) return sendJson(res, 409, { error: 'Ya hay una charla abierta desde otra pestaña o navegador. Cerrala y probá de nuevo.' });
    for (const [t, expires] of tickets) if (expires <= now()) tickets.delete(t);
    const ticket = randomBytes(24).toString('base64url');
    tickets.set(ticket, now() + TICKET_TTL_MS);
    return sendJson(res, 200, { ticket, expires_in: TICKET_TTL_MS / 1000, path: '/api/voice/ws', max_seconds: MAX_SECONDS, idle_seconds: IDLE_SECONDS });
  }

  function reject(socket, status, text) {
    socket.end(`HTTP/1.1 ${status} ${text}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
  }

  function handleUpgrade(req, socket) {
    const url = new URL(req.url, 'http://127.0.0.1');
    if (url.pathname !== '/api/voice/ws') return reject(socket, 404, 'Not Found');
    const ticket = url.searchParams.get('ticket') || '';
    const expires = tickets.get(ticket);
    tickets.delete(ticket);
    if (!expires || expires <= now()) return reject(socket, 401, 'Unauthorized');
    const key = req.headers['sec-websocket-key'];
    if (!key || String(req.headers.upgrade).toLowerCase() !== 'websocket') return reject(socket, 400, 'Bad Request');
    const accept = createHash('sha1').update(key + GUID).digest('base64');
    socket.write(['HTTP/1.1 101 Switching Protocols', 'Upgrade: websocket', 'Connection: Upgrade', `Sec-WebSocket-Accept: ${accept}`, '', ''].join('\r\n'));

    const timers = new Set();
    let frames = 0;
    let lastActivity = now();
    const started = now();
    const later = (fn, ms) => {
      const t = setTimeout(() => {
        timers.delete(t);
        fn();
      }, ms);
      timers.add(t);
    };
    const cancelReply = () => {
      for (const t of timers) clearTimeout(t);
      timers.clear();
    };

    const ws = new MiniSocket(socket, {
      onText(text) {
        lastActivity = now();
        let message;
        try {
          message = JSON.parse(text);
        } catch {
          return;
        }
        if (message.type === 'hello') {
          ws.sendJson({ type: 'hello', transport: 'websocket', session_id: 'sesion-de-desarrollo', audio_params: message.audio_params });
        } else if (message.type === 'listen' && message.state === 'start') {
          cancelReply();
          frames = 0;
        } else if (message.type === 'listen' && message.state === 'stop') {
          const seconds = ((frames * 60) / 1000).toFixed(1).replace('.', ',');
          reply(`(servidor de desarrollo) Me mandaste ${frames} tramas de Opus, ${seconds} s de audio.`);
        } else if (message.type === 'listen' && message.state === 'detect' && typeof message.text === 'string') {
          reply(message.text);
        } else if (message.type === 'abort') {
          cancelReply();
          ws.sendJson({ type: 'tts', state: 'stop', session_id: 'sesion-de-desarrollo' });
        }
      },
      onBinary() {
        lastActivity = now();
        frames++;
      },
      onClose(code) {
        cancelReply();
        clearInterval(watchdog);
        if (active === ws) active = null;
        log(`Hablar (desarrollo): charla cerrada (${code})`);
      },
    });

    function reply(heard) {
      const emotion = EMOTIONS[turn++ % EMOTIONS.length];
      const send = (value) => {
        lastActivity = now();
        ws.sendJson({ ...value, session_id: 'sesion-de-desarrollo' });
      };
      later(() => {
        send({ type: 'stt', text: heard });
        send({ type: 'tts', state: 'start' });
        later(() => {
          send({ type: 'llm', text: '🙂', emotion });
          send({ type: 'tts', state: 'sentence_start', text: `¡Hola! Soy el Clawdin de mentira del servidor de desarrollo (emoción: ${emotion}).` });
          later(() => {
            send({ type: 'tts', state: 'sentence_end' });
            send({ type: 'tts', state: 'sentence_start', text: 'Acá no hay audio: para escucharme de verdad usá el servidor de voz.' });
            later(() => {
              send({ type: 'tts', state: 'sentence_end' });
              send({ type: 'tts', state: 'stop' });
            }, sentenceMs);
          }, sentenceMs);
        }, replyDelayMs);
      }, replyDelayMs);
    }

    const watchdog = setInterval(() => {
      if (now() - started >= MAX_SECONDS * 1000) ws.close(4410, 'too-long');
      else if (now() - lastActivity >= IDLE_SECONDS * 1000) ws.close(4408, 'idle');
    }, 1000);

    if (active) {
      ws.close(4409, 'busy');
      return;
    }
    active = ws;
    log('Hablar (desarrollo): charla abierta');
  }

  return { handleTicket, handleUpgrade };
}
