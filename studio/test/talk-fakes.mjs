// Navegador de mentira para la sección Hablar: WebSocket, WebCodecs (AudioEncoder,
// AudioDecoder, AudioData, EncodedAudioChunk), Web Audio (AudioContext con
// AudioWorklet) y getUserMedia, más un reloj con timers manuales. Lo usan
// studio/test/talk.test.mjs y server/tests/studio_voice_client.mjs (este último
// con un WebSocket de verdad contra el puente del Studio).

export const flush = async (rounds = 20) => {
  for (let i = 0; i < rounds; i++) await Promise.resolve();
};

/** Reloj con setTimeout manual: `await clock.advance(ms)` dispara lo que vence, en orden. */
export function fakeClock(start = 1000) {
  let now = start;
  let nextId = 1;
  const timers = new Map();
  return {
    now: () => now,
    setTimeout(fn, ms = 0) {
      const id = nextId++;
      timers.set(id, { at: now + Math.max(0, ms), fn });
      return id;
    },
    clearTimeout(id) {
      timers.delete(id);
    },
    pending: () => timers.size,
    async advance(ms) {
      const end = now + ms;
      for (;;) {
        await flush();
        const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        timers.delete(due[0]);
        now = Math.max(now, due[1].at);
        due[1].fn();
      }
      now = end;
      await flush();
    },
  };
}

export class FakeWebSocket {
  static instances = [];

  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.closedWith = null;
    this.binaryType = 'blob';
    FakeWebSocket.instances.push(this);
  }

  static get last() {
    return FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
  }

  send(data) {
    if (this.readyState !== 1) throw new Error('InvalidStateError');
    this.sent.push(typeof data === 'string' ? JSON.parse(data) : data);
  }

  close(code = 1000, reason = '') {
    this.closedWith = { code, reason };
    this.readyState = 3;
  }

  // Lo que hace el server.
  open() {
    this.readyState = 1;
    this.onopen?.({});
  }

  receive(message) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }

  receiveBinary(bytes) {
    const copy = Uint8Array.from(bytes);
    this.onmessage?.({ data: copy.buffer });
  }

  serverClose(code) {
    this.readyState = 3;
    this.onclose?.({ code });
  }

  /** Lo mandado, con los binarios como "bin:<largo>". */
  summary() {
    return this.sent.map((m) => (m instanceof Uint8Array ? `bin:${m.length}` : m.type === 'listen' ? `listen:${m.state}` : m.type));
  }
}

export class FakeAudioData {
  constructor(init) {
    this.format = init.format;
    this.sampleRate = init.sampleRate;
    this.numberOfFrames = init.numberOfFrames;
    this.numberOfChannels = init.numberOfChannels;
    this.timestamp = init.timestamp;
    this.data = init.data ? Float32Array.from(init.data) : new Float32Array(init.numberOfFrames);
    this.closed = false;
  }

  copyTo(destination, { planeIndex = 0 } = {}) {
    if (planeIndex !== 0) throw new Error('un solo plano');
    destination.set(this.data.subarray(0, destination.length));
  }

  close() {
    this.closed = true;
  }
}

export class FakeEncodedAudioChunk {
  constructor(init) {
    this.type = init.type;
    this.timestamp = init.timestamp;
    this.data = Uint8Array.from(init.data);
    this.byteLength = this.data.length;
  }

  copyTo(destination) {
    destination.set(this.data);
  }
}

export class FakeAudioEncoder {
  static instances = [];
  static supported = true;

  static async isConfigSupported(config) {
    return { supported: FakeAudioEncoder.supported, config };
  }

  constructor({ output, error }) {
    this.output = output;
    this.error = error;
    this.state = 'unconfigured';
    this.encoded = [];
    this.pending = [];
    FakeAudioEncoder.instances.push(this);
  }

  static get last() {
    return FakeAudioEncoder.instances[FakeAudioEncoder.instances.length - 1];
  }

  configure(config) {
    this.config = config;
    this.state = 'configured';
  }

  // Como el de verdad: la salida llega después (acá, en una microtarea), un paquete por trama.
  encode(data) {
    if (data.closed) throw new Error('AudioData cerrado');
    const index = this.encoded.length;
    this.encoded.push({ frames: data.numberOfFrames, sampleRate: data.sampleRate, timestamp: data.timestamp, format: data.format });
    const packet = new Uint8Array(40 + (index % 7)).fill(index + 1);
    const done = Promise.resolve().then(() => this.output(new FakeEncodedAudioChunk({ type: 'key', timestamp: data.timestamp, data: packet })));
    this.pending.push(done);
  }

  async flush() {
    await Promise.all(this.pending.splice(0));
  }

  close() {
    this.state = 'closed';
  }
}

export class FakeAudioDecoder {
  static instances = [];
  static supported = true;

  static async isConfigSupported(config) {
    return { supported: FakeAudioDecoder.supported, config };
  }

  constructor({ output, error }) {
    this.output = output;
    this.error = error;
    this.state = 'unconfigured';
    this.decoded = [];
    FakeAudioDecoder.instances.push(this);
  }

  static get last() {
    return FakeAudioDecoder.instances[FakeAudioDecoder.instances.length - 1];
  }

  configure(config) {
    this.config = config;
    this.state = 'configured';
  }

  // Cada paquete son 60 ms a 24 kHz (1440 muestras).
  decode(chunk) {
    this.decoded.push(chunk);
    Promise.resolve().then(() => this.output(new FakeAudioData({
      format: 'f32-planar', sampleRate: 24000, numberOfFrames: 1440, numberOfChannels: 1, timestamp: chunk.timestamp,
      data: new Float32Array(1440).fill(0.1),
    })));
  }

  close() {
    this.state = 'closed';
  }
}

export class FakeAudioWorkletNode {
  static instances = [];

  constructor(context, name, options) {
    this.context = context;
    this.name = name;
    this.options = options;
    // posted: lo que la página le avisa al worklet ({capture: true|false}).
    this.port = { onmessage: null, posted: [], postMessage(message) { this.posted.push(message); } };
    this.connections = [];
    FakeAudioWorkletNode.instances.push(this);
  }

  static get last() {
    return FakeAudioWorkletNode.instances[FakeAudioWorkletNode.instances.length - 1];
  }

  connect(node) {
    this.connections.push(node);
  }

  disconnect() {
    this.connections = [];
  }

  /** ¿La página le pidió bloques? (el último {capture} que le mandó) */
  get capturing() {
    return Boolean(this.port.posted.at(-1)?.capture);
  }

  /** Lo que mandaría talk-worklet.js: bloques de muestras a la frecuencia del contexto. */
  feed(samples, block = 512) {
    if (!this.capturing) return; // como talk-worklet.js: callado hasta que la página le pide
    for (let i = 0; i < samples.length; i += block) this.port.onmessage?.({ data: Float32Array.from(samples.subarray(i, i + block)) });
  }
}

function fakeNode() {
  return { connections: [], connect(node) { this.connections.push(node); }, disconnect() { this.connections = []; } };
}

export class FakeAudioContext {
  static instances = [];
  static rejectSampleRate = false;

  constructor(options = {}) {
    if (options.sampleRate && FakeAudioContext.rejectSampleRate) throw new Error('NotSupportedError');
    this.sampleRate = options.sampleRate ?? 48000;
    this.currentTime = 0;
    this.state = 'running';
    this.destination = fakeNode();
    this.sources = [];
    this.modules = [];
    this.audioWorklet = { addModule: async (url) => { this.modules.push(url); } };
    FakeAudioContext.instances.push(this);
  }

  createMediaStreamSource(stream) {
    return { ...fakeNode(), stream };
  }

  createGain() {
    return { ...fakeNode(), gain: { value: 1 } };
  }

  createBuffer(channels, length, sampleRate) {
    return { numberOfChannels: channels, length, sampleRate, duration: length / sampleRate, copyToChannel() {} };
  }

  createBufferSource() {
    const context = this;
    const source = {
      ...fakeNode(),
      buffer: null,
      onended: null,
      startAt: null,
      stopped: false,
      start(at) {
        this.startAt = at;
        context.sources.push(this);
      },
      stop() {
        this.stopped = true;
      },
    };
    return source;
  }

  /** Avanza el reloj de audio y termina lo que ya sonó. */
  play(seconds) {
    this.currentTime += seconds;
    for (const source of this.sources) {
      if (!source.ended && !source.stopped && source.startAt + source.buffer.duration <= this.currentTime + 1e-9) {
        source.ended = true;
        source.onended?.();
      }
    }
  }

  async resume() {
    this.state = 'running';
  }

  async close() {
    this.state = 'closed';
  }
}

export function fakeMediaDevices({ error = null } = {}) {
  const calls = [];
  const tracks = [];
  return {
    calls,
    tracks,
    async getUserMedia(constraints) {
      calls.push(constraints);
      if (error) throw error;
      const track = {
        kind: 'audio',
        enabled: true,
        stopped: false,
        listeners: {},
        stop() { this.stopped = true; }, // como el de verdad: stop() no dispara "ended"
        addEventListener(type, fn) { (this.listeners[type] ??= []).push(fn); },
        /** Se desenchufó el micrófono. */
        end() {
          this.stopped = true;
          for (const fn of this.listeners.ended ?? []) fn({ type: 'ended' });
        },
      };
      tracks.push(track);
      return { getAudioTracks: () => [track], getTracks: () => [track] };
    },
  };
}

export function resetFakes() {
  for (const cls of [FakeWebSocket, FakeAudioEncoder, FakeAudioDecoder, FakeAudioWorkletNode, FakeAudioContext]) cls.instances = [];
  FakeAudioEncoder.supported = true;
  FakeAudioDecoder.supported = true;
  FakeAudioContext.rejectSampleRate = false;
}

/** Todo lo que talk.js pide del navegador, de mentira (WebSocket se puede cambiar por uno de verdad). */
export function fakeEnv({ clock = fakeClock(), mediaDevices = fakeMediaDevices(), WebSocket = FakeWebSocket, location = new URL('https://clawdin.example.com/#/hablar'), ...rest } = {}) {
  return {
    WebSocket,
    AudioEncoder: FakeAudioEncoder,
    AudioDecoder: FakeAudioDecoder,
    AudioData: FakeAudioData,
    EncodedAudioChunk: FakeEncodedAudioChunk,
    AudioContext: FakeAudioContext,
    AudioWorkletNode: FakeAudioWorkletNode,
    mediaDevices,
    location,
    isSecureContext: true,
    setTimeout: clock.setTimeout,
    clearTimeout: clock.clearTimeout,
    now: clock.now,
    workletUrl: 'js/talk-worklet.js',
    clock,
    ...rest,
  };
}

/** Un tono de `ms` milisegundos a `rate` Hz (para que el medidor se mueva). */
export function tone(ms, rate = 16000, amplitude = 0.3) {
  const n = Math.round((rate * ms) / 1000);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = amplitude * Math.sin((2 * Math.PI * 220 * i) / rate);
  return out;
}
