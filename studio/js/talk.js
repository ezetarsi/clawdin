// Hablar con Clawdin desde el navegador (sección Hablar).
//
//   micrófono ─ getUserMedia ─▶ AudioWorklet (talk-worklet.js) ─▶ 16 kHz mono ─▶ tramas de 60 ms
//      ─▶ AudioEncoder (WebCodecs, Opus) ─▶ WebSocket del Studio (/api/voice/ws?ticket=…) ─▶ xiaozhi
//   xiaozhi ─▶ stt, llm (emoción), tts y Opus 24 kHz ─▶ AudioDecoder ─▶ cola con tiempos en un AudioContext
//
// Es el mismo protocolo que el aparato (docs/arquitectura.md §2), en modo manual:
// apretás, el Studio manda "listen start", las tramas y, al soltar, "listen stop".
// El ticket lo da POST /api/voice/ticket con el token del Studio (el navegador no
// puede mandar Authorization al abrir un WebSocket); vence a los 30 s y sirve una vez.
//
// Todo lo del navegador (WebSocket, WebCodecs, AudioContext, getUserMedia) entra
// por `env`, así los tests lo reemplazan por objetos de mentira. Nada de este
// módulo toca `window` al importarse.

export const MIC_SAMPLE_RATE = 16000;
export const FRAME_MS = 60;
export const FRAME_SAMPLES = (MIC_SAMPLE_RATE * FRAME_MS) / 1000; // 960
// Lo que manda xiaozhi (config.yaml de fábrica, xiaozhi.audio_params). El decodificador
// de Opus puede sacar cualquier frecuencia; la cola usa la que trae cada AudioData.
export const OUTPUT_SAMPLE_RATE = 24000;
export const OPUS_BITRATE = 24000;
// Un toque más corto que esto no es "mantener apretado": deja el micrófono abierto
// hasta el próximo toque (así también se usa con un clic o con un lector de pantalla).
export const MIN_PRESS_MS = 350;
// Menos de esto (unas 3 tramas) no alcanza para que el server entienda algo.
export const MIN_TURN_FRAMES = 4;
export const MAX_TURN_MS = 30_000;
// Al soltar, el micrófono sigue abierto un ratito: lo que quedaba en camino (el bloque
// del AudioWorklet a medio llenar, la latencia del grafo y del AEC) es el final de la frase.
export const RELEASE_TAIL_MS = 200;
// xiaozhi procesa las tramas en otro hilo: un respiro antes del "listen stop" para que llegue la última.
export const STOP_DELAY_MS = 100;
// Más que lo que el puente tarda en rendirse con xiaozhi (CONNECT_BUDGET de voice_bridge.py,
// 8 s): así se ve su explicación (4502) y no "no contestó el saludo".
export const HELLO_TIMEOUT_MS = 12_000;
// Desde que soltás hasta el texto reconocido (stt): el ASR tarda 1 o 2 s, así que sin
// stt a los 8 s es que no entendió nada. Escribiendo no hay ASR, pero sí intents y Claude.
export const STT_TIMEOUT_MS = 8_000;
export const ANSWER_TIMEOUT_MS = 15_000;
// Del texto reconocido a la respuesta.
export const REPLY_TIMEOUT_MS = 40_000;
// Si después de interrumpir no llega el "tts stop" que contesta el abort, se deja de esperarlo.
export const DISCARD_TIMEOUT_MS = 5_000;
export const MAX_TYPED_TEXT = 300;
export const PLAYBACK_LEAD_S = 0.12;
export const WORKLET_NAME = 'clawdin-capture';
export const WORKLET_URL = new URL('./talk-worklet.js', import.meta.url);

/** Lo que explica la página para cada cierre del puente (server/clawdin/studio_api/voice_bridge.py). */
export const CLOSE_MESSAGES = {
  1001: 'El Studio se reinició y cortó la charla. Volvé a empezarla en un ratito.',
  1006: 'Se cortó la conexión con el Studio. ¿Sigue habiendo internet?',
  1009: 'El navegador mandó un mensaje demasiado grande y se cortó la charla.',
  4000: 'Clawdin cerró la charla. Cuando quieras, empezá otra.',
  4400: 'El navegador mandó algo que el Studio no entiende y se cortó la charla.',
  4408: 'La charla se cerró porque pasó un rato sin que nadie hablara.',
  4409: 'Ya hay una charla abierta en otra pestaña o navegador. Cerrala y probá de nuevo.',
  4410: 'La charla llegó a su tiempo máximo y se cerró. Podés empezar otra.',
  4502: 'No pude conectar con el servidor de voz. Revisá que esté andando y que tenga las claves de Groq (u OpenAI) y Anthropic.',
  4503: 'Se cortó la conexión con el servidor de voz.',
};

export function closeMessage(code) {
  return CLOSE_MESSAGES[code] ?? `Se cortó la charla (código ${code}).`;
}

/** wss://<este host>/api/voice/ws?ticket=… (ws:// si la página va por http). */
export function voiceSocketUrl(location, apiBase, ticket) {
  const base = String(apiBase || '/api').replace(/\/+$/, '');
  const url = new URL(`${base}/voice/ws`, location.href);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  url.search = '';
  url.searchParams.set('ticket', ticket);
  return url.toString();
}

// ---------------------------------------------------------------- qué hace falta

/** Lo que falta en este navegador para hablar (vacío si está todo). Síncrono. */
export function talkSupport(env) {
  const problems = [];
  if (env.isSecureContext === false) {
    problems.push({ id: 'insecure', message: 'El micrófono sólo anda en una página segura: abrí el Studio con https (o como localhost, en la misma compu).' });
  }
  if (typeof env.mediaDevices?.getUserMedia !== 'function') {
    problems.push({ id: 'mic', message: 'Este navegador no deja usar el micrófono desde una página.' });
  }
  const webcodecs = ['AudioEncoder', 'AudioDecoder', 'AudioData', 'EncodedAudioChunk'].filter((name) => typeof env[name] !== 'function');
  if (webcodecs.length) {
    problems.push({ id: 'webcodecs', message: `Este navegador no tiene WebCodecs para audio (${webcodecs.join(', ')}). Abrí el Studio en Chrome o Edge actualizados.` });
  }
  if (typeof env.AudioContext !== 'function' || typeof env.AudioWorkletNode !== 'function') {
    problems.push({ id: 'webaudio', message: 'Este navegador no tiene Web Audio con AudioWorklet.' });
  }
  if (typeof env.WebSocket !== 'function') {
    problems.push({ id: 'websocket', message: 'Este navegador no tiene WebSocket.' });
  }
  return problems;
}

export function encoderConfig() {
  return {
    codec: 'opus',
    sampleRate: MIC_SAMPLE_RATE,
    numberOfChannels: 1,
    bitrate: OPUS_BITRATE,
    opus: { format: 'opus', frameDuration: FRAME_MS * 1000 },
  };
}

export function decoderConfig() {
  return { codec: 'opus', sampleRate: OUTPUT_SAMPLE_RATE, numberOfChannels: 1 };
}

/** ¿Opus de ida y de vuelta? (isConfigSupported es asíncrono). Devuelve un problema o null. */
export async function checkOpus(env) {
  try {
    const [enc, dec] = await Promise.all([
      env.AudioEncoder.isConfigSupported(encoderConfig()),
      env.AudioDecoder.isConfigSupported(decoderConfig()),
    ]);
    if (!enc?.supported) return { id: 'opus-encoder', message: 'Este navegador no sabe codificar Opus a 16 kHz en tramas de 60 ms. Probá con Chrome o Edge actualizados.' };
    if (!dec?.supported) return { id: 'opus-decoder', message: 'Este navegador no sabe decodificar Opus. Probá con Chrome o Edge actualizados.' };
    return null;
  } catch (err) {
    return { id: 'opus', message: `No pude probar el códec Opus: ${err?.message || err}` };
  }
}

/** El texto para cada error de getUserMedia. */
export function micErrorMessage(err) {
  switch (err?.name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return 'No me dejaste usar el micrófono. Tocá el candado (o el ícono del micrófono) al lado de la dirección, en "Micrófono" elegí "Permitir" y volvé a tocar "Empezar a charlar".';
    case 'NotFoundError':
    case 'OverconstrainedError':
      return 'No encontré ningún micrófono. Enchufá uno (o prendé el de la notebook) y probá de nuevo.';
    case 'NotReadableError':
    case 'AbortError':
      return 'El micrófono lo está usando otro programa (¿una videollamada?). Cerralo y probá de nuevo.';
    default:
      return `No pude abrir el micrófono: ${err?.message || err}`;
  }
}

// ---------------------------------------------------------------- audio del micrófono

/** Remuestreo lineal en flujo (el AudioContext puede no estar a 16 kHz). */
export class Resampler {
  constructor(from, to) {
    this.from = from;
    this.to = to;
    this.ratio = from / to;
    this.pos = 0; // posición de la próxima muestra de salida, en muestras de entrada (relativa al bloque)
    this.last = 0; // la última muestra del bloque anterior
  }

  process(input) {
    if (this.from === this.to) return input;
    const n = input.length;
    if (!n) return new Float32Array(0);
    const out = [];
    // pos va de -1 (la última muestra del bloque anterior) a n - 1.
    while (this.pos < n - 1) {
      const i = Math.floor(this.pos);
      const frac = this.pos - i;
      const a = i < 0 ? this.last : input[i];
      out.push(a + (input[i + 1] - a) * frac);
      this.pos += this.ratio;
    }
    this.last = input[n - 1];
    this.pos -= n;
    return Float32Array.from(out);
  }

  reset() {
    this.pos = 0;
    this.last = 0;
  }
}

/** Junta muestras sueltas en tramas de `size` (960 = 60 ms a 16 kHz). */
export class FrameChunker {
  constructor(size = FRAME_SAMPLES) {
    this.size = size;
    this.buffer = new Float32Array(size);
    this.fill = 0;
  }

  push(samples) {
    const frames = [];
    let offset = 0;
    while (offset < samples.length) {
      const take = Math.min(this.size - this.fill, samples.length - offset);
      this.buffer.set(samples.subarray(offset, offset + take), this.fill);
      this.fill += take;
      offset += take;
      if (this.fill === this.size) {
        frames.push(this.buffer);
        this.buffer = new Float32Array(this.size);
        this.fill = 0;
      }
    }
    return frames;
  }

  /** La trama a medias, completada con silencio (null si no hay nada). */
  flush() {
    if (!this.fill) return null;
    const frame = this.buffer;
    this.buffer = new Float32Array(this.size);
    this.fill = 0;
    return frame;
  }

  reset() {
    this.buffer = new Float32Array(this.size);
    this.fill = 0;
  }
}

/** Nivel de una trama, de 0 a 1 (para el medidor). */
export function frameLevel(frame) {
  if (!frame?.length) return 0;
  let sum = 0;
  for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
  const rms = Math.sqrt(sum / frame.length);
  // -50 dBFS es silencio, -10 dBFS es hablar fuerte.
  const db = 20 * Math.log10(rms || 1e-9);
  return Math.max(0, Math.min(1, (db + 50) / 40));
}

/** El PCM mono en float de un AudioData del decodificador. */
export function audioDataToFloat32(data) {
  const frames = data.numberOfFrames;
  const out = new Float32Array(frames);
  try {
    data.copyTo(out, { planeIndex: 0, format: 'f32-planar' });
    return out;
  } catch {
    // Navegadores que no convierten el formato al copiar.
  }
  const channels = data.numberOfChannels || 1;
  if (data.format === 'f32-planar') {
    data.copyTo(out, { planeIndex: 0 });
    return out;
  }
  if (data.format === 'f32') {
    const all = new Float32Array(frames * channels);
    data.copyTo(all, { planeIndex: 0 });
    for (let i = 0; i < frames; i++) out[i] = all[i * channels];
    return out;
  }
  if (data.format === 's16' || data.format === 's16-planar') {
    const planar = data.format === 's16-planar';
    const all = new Int16Array(planar ? frames : frames * channels);
    data.copyTo(all, { planeIndex: 0 });
    for (let i = 0; i < frames; i++) out[i] = all[planar ? i : i * channels] / 32768;
    return out;
  }
  throw new Error(`formato de audio que no conozco: ${data.format}`);
}

// ---------------------------------------------------------------- reproducción

/**
 * Cola de reproducción sin cortes: cada pedazo arranca justo donde termina el
 * anterior (tiempos del AudioContext). Si la cola se vació, el próximo arranca
 * con un colchón chico (`lead`) para absorber el jitter de la red.
 */
export function createPlayback(ctx, { lead = PLAYBACK_LEAD_S, onIdle = () => {} } = {}) {
  const sources = new Set();
  let nextTime = 0;
  return {
    enqueue(pcm, sampleRate) {
      if (!pcm?.length) return;
      const buffer = ctx.createBuffer(1, pcm.length, sampleRate);
      buffer.copyToChannel(pcm, 0);
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(ctx.destination);
      const now = ctx.currentTime;
      if (nextTime < now + 0.01) nextTime = now + lead;
      source.start(nextTime);
      nextTime += buffer.duration;
      sources.add(source);
      source.onended = () => {
        sources.delete(source);
        if (!sources.size) onIdle();
      };
    },
    /** Corta lo que está sonando y lo que estaba en cola. */
    stop() {
      for (const source of sources) {
        source.onended = null;
        try {
          source.stop();
        } catch {
          // ya había terminado
        }
      }
      sources.clear();
      nextTime = 0;
    },
    get busy() {
      return sources.size > 0;
    },
    /** Segundos de audio que faltan sonar. */
    get pending() {
      return sources.size ? Math.max(0, nextTime - ctx.currentTime) : 0;
    },
  };
}

// ---------------------------------------------------------------- la cara

/**
 * Emoción de xiaozhi (EMOJI_MAP) → gesto de la cara: la misma tabla que
 * GestureDirector::OnEmotion en firmware/clawdin/director/gesture_director.cc
 * (un test las compara). `base` se ve mientras habla; `oneShot` es un gesto de una vez.
 */
export const EMOTION_GESTURES = {
  happy: { base: 'contento' },
  relaxed: { base: 'contento' },
  cool: { base: 'contento' },
  confident: { base: 'contento' },
  winking: { base: 'contento' },
  delicious: { base: 'contento' },
  silly: { base: 'contento' },
  embarrassed: { base: 'contento' },
  laughing: { base: 'contento', oneShot: 'risa' },
  funny: { base: 'contento', oneShot: 'risa' },
  sad: { base: 'triste' },
  crying: { base: 'triste' },
  angry: { base: 'enojado' },
  loving: { base: 'enamorado' },
  kissy: { base: 'enamorado' },
  surprised: { oneShot: 'sorprendido' },
  shocked: { oneShot: 'sorprendido' },
  thinking: { base: 'pensando' },
  confused: { base: 'confundido' },
};

export function emotionGesture(emotion) {
  return EMOTION_GESTURES[emotion] ?? null;
}

/** El gesto de fondo de cada estado de la charla. */
export const STATUS_GESTURES = {
  off: 'reposo',
  connecting: 'reposo',
  ready: 'reposo',
  listening: 'escuchando',
  thinking: 'pensando',
  speaking: 'hablando',
};

// Como el modo oficina del aparato: la emoción se ve un rato al empezar a hablar y vuelve a "hablando".
export const EMOTION_SHOW_MS = 2500;
export const ONE_SHOT_MS = { risa: 3000, sorprendido: 3000, no_entendi: 3000, ups: 2000, sin_senal: 4000 };

/**
 * Le dice a la carita (connectFace de ui.js) qué mostrar. Un gesto de una vez
 * no se pisa con el de fondo: el fondo se manda cuando termina.
 * Con movimiento reducido no hay gestos de una vez y la emoción queda quieta
 * todo el turno, sin ir y venir.
 */
export function createFaceDirector(face, { setTimeout: later = globalThis.setTimeout, clearTimeout: cancel = globalThis.clearTimeout, reducedMotion = false } = {}) {
  let base = null;
  let shown = null;
  let shotTimer = null;
  let emotionTimer = null;
  let emotionBase = null;
  let status = 'off';

  const show = (id) => {
    if (id && id !== shown) {
      shown = id;
      face.setGesture(id);
    }
  };
  const refresh = () => {
    if (!shotTimer) show(base);
  };
  const setBase = (id) => {
    base = id;
    refresh();
  };
  const oneShot = (id) => {
    if (reducedMotion || !id) return;
    cancel(shotTimer);
    shown = id;
    face.setGesture(id);
    shotTimer = later(() => {
      shotTimer = null;
      shown = null; // el gesto de una vez puede haber cambiado el fondo de la cara (after: 'reposo')
      refresh();
    }, ONE_SHOT_MS[id] ?? 3000);
  };

  return {
    status(next) {
      if (next === status) return;
      status = next;
      if (next !== 'speaking') {
        cancel(emotionTimer);
        emotionTimer = null;
        if (next !== 'thinking') emotionBase = null;
      }
      if (next === 'speaking' && emotionBase) {
        setBase(emotionBase);
        if (!reducedMotion) {
          emotionTimer = later(() => {
            emotionTimer = null;
            if (status === 'speaking') setBase(STATUS_GESTURES.speaking);
          }, EMOTION_SHOW_MS);
        }
        return;
      }
      setBase(STATUS_GESTURES[next] ?? 'reposo');
    },
    emotion(name) {
      if (name === 'neutral') {
        emotionBase = null;
        return;
      }
      const gesture = emotionGesture(name);
      if (!gesture) return;
      if (gesture.base) {
        emotionBase = gesture.base;
        if (status === 'speaking') {
          setBase(gesture.base);
          cancel(emotionTimer);
          emotionTimer = reducedMotion ? null : later(() => {
            emotionTimer = null;
            if (status === 'speaking') setBase(STATUS_GESTURES.speaking);
          }, EMOTION_SHOW_MS);
        }
      }
      if (gesture.oneShot) oneShot(gesture.oneShot);
    },
    oneShot,
    destroy() {
      cancel(shotTimer);
      cancel(emotionTimer);
      shotTimer = null;
      emotionTimer = null;
    },
  };
}

// ---------------------------------------------------------------- la charla

let nextEntryId = 1;

/**
 * La charla: conexión, micrófono, códecs, protocolo, transcripción y estados.
 *
 * `env`: {WebSocket, AudioEncoder, AudioDecoder, AudioData, EncodedAudioChunk,
 * AudioContext, AudioWorkletNode, mediaDevices, location, isSecureContext,
 * setTimeout, clearTimeout, now, workletUrl}.
 * `onChange(state, what)` avisa cada cambio ("status", "transcript", "level",
 * "emotion", "notice", "latched").
 */
export function createTalkSession({ api, env, onChange = () => {} }) {
  const later = env.setTimeout ?? globalThis.setTimeout;
  const cancel = env.clearTimeout ?? globalThis.clearTimeout;
  const now = env.now ?? (() => Date.now());

  const state = {
    status: 'off', // off | connecting | ready | listening | thinking | speaking
    latched: false, // el micrófono quedó abierto con un toque (se cierra con otro)
    transcript: [], // [{id, role: 'user' | 'clawdin', text}]
    level: 0,
    emotion: null,
    notice: null, // {kind: 'error' | 'warn' | 'info', text}
    limits: null, // {max_seconds, idle_seconds} del ticket
  };

  let ws = null;
  let stream = null;
  let track = null;
  let captureCtx = null;
  let playbackCtx = null;
  let workletNode = null;
  let sourceNode = null;
  let sinkNode = null;
  let encoder = null;
  let decoder = null;
  let playback = null;
  let resampler = null;
  const chunker = new FrameChunker(FRAME_SAMPLES);
  let capturing = false;
  let encodedSamples = 0;
  let decodedChunks = 0;
  let turnFrames = 0;
  let pressAt = 0;
  let stopOnRelease = false;
  let stopping = false; // soltaste y corre la cola del micrófono (RELEASE_TAIL_MS)
  let ttsDone = true;
  let replyOpen = null; // la entrada de Clawdin que se está escribiendo
  // Después de interrumpir (abort): lo que llegue de la respuesta vieja se tira, hasta el
  // "tts stop" con el que xiaozhi contesta el abort (abortHandle.py lo manda en el acto).
  let discarding = false;
  // ¿Ya llegó el stt (o el "tts start") del turno que mandamos? Un "tts stop" de antes
  // (uno que se cruzó con el abort) no termina el turno nuevo.
  let turnHeard = true;
  let helloTimer = null;
  let turnTimer = null;
  let answerTimer = null;
  let discardTimer = null;
  let closing = false; // cerramos nosotros: no es un error
  let connectRun = 0;
  let connectBusy = false; // un connect() a medias (no se arranca otro hasta que termine)

  const emit = (what) => onChange(state, what);

  function setStatus(status) {
    if (state.status === status) return;
    state.status = status;
    if (status !== 'listening') {
      state.latched = false;
      state.level = 0;
      // Fuera de "listening" nunca sale audio, pase lo que pase con los mensajes del server.
      if (capturing) setCapture(false);
    }
    if (status !== 'speaking' && status !== 'thinking') state.emotion = null;
    emit('status');
  }

  function setNotice(kind, text) {
    state.notice = text ? { kind, text } : null;
    emit('notice');
  }

  function clearTimers() {
    for (const timer of [helloTimer, turnTimer, answerTimer, discardTimer]) cancel(timer);
    helloTimer = turnTimer = answerTimer = discardTimer = null;
  }

  /** Prende o apaga la salida del micrófono: la pista y los bloques del AudioWorklet. */
  function setCapture(on) {
    capturing = on;
    if (track) track.enabled = on;
    workletNode?.port?.postMessage?.({ capture: on });
  }

  function send(message) {
    if (ws && ws.readyState === 1) ws.send(typeof message === 'string' ? message : JSON.stringify(message));
  }

  // ------------------------------------------------------------ armado y desarmado

  function teardown() {
    clearTimers();
    capturing = false;
    playback?.stop();
    playback = null;
    if (workletNode?.port) workletNode.port.onmessage = null;
    for (const node of [sourceNode, workletNode, sinkNode]) {
      try {
        node?.disconnect();
      } catch {
        // ya desconectado
      }
    }
    sourceNode = workletNode = sinkNode = null;
    for (const t of stream?.getTracks?.() ?? []) t.stop();
    stream = null;
    track = null;
    for (const ctx of [captureCtx, playbackCtx]) {
      if (ctx && ctx.state !== 'closed') ctx.close().catch(() => {});
    }
    captureCtx = playbackCtx = null;
    for (const codec of [encoder, decoder]) {
      try {
        if (codec && codec.state !== 'closed') codec.close();
      } catch {
        // ya cerrado
      }
    }
    encoder = decoder = null;
    if (ws) {
      ws.onopen = ws.onmessage = ws.onerror = ws.onclose = null;
      if (ws.readyState === 0 || ws.readyState === 1) {
        try {
          ws.close(1000, 'bye');
        } catch {
          // ya cerrado
        }
      }
    }
    ws = null;
    resampler = null;
    chunker.reset();
    replyOpen = null;
    ttsDone = true;
    discarding = false;
    turnHeard = true;
    stopping = false;
  }

  function fail(text, kind = 'error') {
    teardown();
    setStatus('off');
    setNotice(kind, text);
  }

  async function openMicrophone() {
    stream = await env.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    });
    const current = stream.getAudioTracks?.()[0] ?? stream.getTracks?.()[0] ?? null;
    track = current;
    // Entre turno y turno la pista va apagada: aunque algo falle, no sale audio sin apretar.
    if (track) track.enabled = false;
    // Se desenchufó o el sistema lo sacó (stop() no dispara "ended": terminar la charla no entra acá).
    current?.addEventListener?.('ended', () => {
      if (track === current) fail('Se desconectó el micrófono. Enchufalo (o elegí otro) y volvé a empezar la charla.');
    });
  }

  // Los AudioContext se crean dentro del clic de "Empezar": creados después de
  // esperar el permiso del micrófono, Chrome los puede dejar suspendidos.
  function createContexts() {
    try {
      captureCtx = new env.AudioContext({ sampleRate: MIC_SAMPLE_RATE, latencyHint: 'interactive' });
    } catch {
      captureCtx = new env.AudioContext({ latencyHint: 'interactive' });
    }
    playbackCtx = new env.AudioContext({ latencyHint: 'interactive' });
  }

  async function startCapture() {
    await captureCtx.audioWorklet.addModule(String(env.workletUrl ?? WORKLET_URL));
    sourceNode = captureCtx.createMediaStreamSource(stream);
    // 'explicit': un micrófono estéreo se mezcla a mono (con 'max', channelCount no hace nada).
    workletNode = new env.AudioWorkletNode(captureCtx, WORKLET_NAME, { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: 'explicit' });
    // El nodo tiene que llegar al destino para que el contexto lo procese; con volumen 0 no suena.
    sinkNode = captureCtx.createGain();
    sinkNode.gain.value = 0;
    sourceNode.connect(workletNode);
    workletNode.connect(sinkNode);
    sinkNode.connect(captureCtx.destination);
    resampler = new Resampler(captureCtx.sampleRate, MIC_SAMPLE_RATE);
    workletNode.port.onmessage = (event) => onMicSamples(event.data);
    await captureCtx.resume?.();
  }

  function startCodecs() {
    encoder = new env.AudioEncoder({
      output: (chunk) => {
        const bytes = new Uint8Array(chunk.byteLength);
        chunk.copyTo(bytes);
        if (ws && ws.readyState === 1) ws.send(bytes);
      },
      error: (err) => fail(`Se trabó el codificador de audio: ${err?.message || err}`),
    });
    encoder.configure(encoderConfig());
    playback = createPlayback(playbackCtx, { onIdle: () => maybeFinishSpeaking() });
    decoder = createDecoder();
  }

  function createDecoder() {
    const dec = new env.AudioDecoder({
      output: (data) => {
        try {
          // Lo que sale de un decodificador descartado (al interrumpir) ya no suena.
          if (dec === decoder && playback) playback.enqueue(audioDataToFloat32(data), data.sampleRate);
        } finally {
          data.close();
        }
      },
      // Un paquete roto no corta la charla: se arma otro decodificador para el que sigue.
      error: () => {
        if (decoder === dec) decoder = null;
      },
    });
    dec.configure(decoderConfig());
    return dec;
  }

  /** Tira lo que el decodificador tenía pendiente; el próximo audio arma otro. */
  function dropDecoder() {
    const old = decoder;
    decoder = null;
    try {
      if (old && old.state !== 'closed') old.close();
    } catch {
      // ya cerrado
    }
  }

  /** Interrumpe la respuesta en curso: abort, silencio y nada de lo viejo hasta su "tts stop". */
  function interrupt() {
    send({ type: 'abort' });
    playback?.stop();
    dropDecoder();
    ttsDone = true;
    replyOpen = null;
    discarding = true;
    cancel(discardTimer);
    discardTimer = later(() => {
      discardTimer = null;
      discarding = false;
    }, DISCARD_TIMEOUT_MS);
  }

  // ------------------------------------------------------------ conexión

  async function connect() {
    if (state.status !== 'off' || connectBusy) return;
    connectBusy = true;
    try {
      await openSession(++connectRun);
    } finally {
      connectBusy = false;
    }
  }

  async function openSession(run) {
    // Si mientras tanto se tocó "Terminar", se suelta lo que se haya abierto en el camino.
    const stale = () => {
      if (run === connectRun) return false;
      teardown();
      return true;
    };
    closing = false;
    setNotice(null);
    const problems = talkSupport(env);
    if (problems.length) {
      setNotice('error', problems.map((p) => p.message).join(' '));
      return;
    }
    setStatus('connecting');
    try {
      createContexts();
    } catch (err) {
      fail(`No pude preparar el audio: ${err?.message || err}`);
      return;
    }
    const opus = await checkOpus(env);
    if (stale()) return;
    if (opus) {
      fail(opus.message);
      return;
    }
    try {
      await openMicrophone();
    } catch (err) {
      if (!stale()) fail(micErrorMessage(err));
      return;
    }
    if (stale()) return;
    let ticket;
    try {
      await startCapture();
      if (stale()) return;
      startCodecs();
      ticket = await api.voiceTicket();
    } catch (err) {
      if (!stale()) fail(err?.name === 'ApiError' ? apiErrorText(err) : `No pude preparar el audio: ${err?.message || err}`);
      return;
    }
    if (stale()) return;
    state.limits = { max_seconds: ticket.max_seconds ?? null, idle_seconds: ticket.idle_seconds ?? null };
    try {
      ws = new env.WebSocket(voiceSocketUrl(env.location, api.baseUrl, ticket.ticket));
    } catch (err) {
      fail(`No pude abrir la conexión de voz: ${err?.message || err}`);
      return;
    }
    ws.binaryType = 'arraybuffer';
    let opened = false;
    ws.onopen = () => {
      opened = true;
      send({ type: 'hello', version: 1, transport: 'websocket', features: {}, audio_params: { format: 'opus', sample_rate: MIC_SAMPLE_RATE, channels: 1, frame_duration: FRAME_MS } });
    };
    ws.onmessage = (event) => onSocketMessage(event.data);
    ws.onerror = () => {};
    ws.onclose = (event) => {
      if (closing) return;
      const code = !opened ? 'no-open' : event.code;
      const text = code === 'no-open'
        ? 'No pude abrir la conexión de voz con el Studio. Probá de nuevo; si sigue igual, recargá la página.'
        : closeMessage(code);
      fail(text, code === 4000 || code === 4408 || code === 4410 ? 'info' : 'error');
    };
    helloTimer = later(() => {
      if (state.status === 'connecting') fail('El servidor de voz no contestó el saludo. Revisá que xiaozhi esté andando.');
    }, HELLO_TIMEOUT_MS);
  }

  function apiErrorText(err) {
    if (err?.status === 409 || err?.status === 503) return err.detail || err.message;
    const detail = err?.detail && err.detail !== err.message ? ` (${err.detail})` : '';
    return `No pude pedir permiso para hablar: ${err?.message || err}${detail}`;
  }

  function disconnect() {
    connectRun++;
    closing = true;
    teardown();
    setStatus('off');
  }

  // ------------------------------------------------------------ micrófono

  function onMicSamples(samples) {
    if (!capturing || !resampler || !(samples instanceof Float32Array)) return;
    for (const frame of chunker.push(resampler.process(samples))) encodeFrame(frame);
  }

  function encodeFrame(frame) {
    if (!encoder || encoder.state !== 'configured') return;
    const data = new env.AudioData({
      format: 'f32-planar',
      sampleRate: MIC_SAMPLE_RATE,
      numberOfFrames: frame.length,
      numberOfChannels: 1,
      timestamp: Math.round((encodedSamples * 1_000_000) / MIC_SAMPLE_RATE),
      data: frame,
    });
    encodedSamples += frame.length;
    turnFrames++;
    try {
      encoder.encode(data);
    } finally {
      data.close();
    }
    const level = frameLevel(frame);
    if (Math.abs(level - state.level) > 0.02) {
      state.level = level;
      emit('level');
    }
  }

  function startTalking() {
    if (!['ready', 'thinking', 'speaking'].includes(state.status)) return false;
    // Interrumpirlo, como al decir la palabra de activación mientras habla.
    if (state.status === 'speaking' || state.status === 'thinking') interrupt();
    cancel(answerTimer);
    answerTimer = null;
    playbackCtx?.resume?.()?.catch?.(() => {});
    send({ type: 'listen', state: 'start', mode: 'manual' });
    chunker.reset();
    resampler?.reset();
    turnFrames = 0;
    setNotice(null);
    setStatus('listening');
    setCapture(true);
    cancel(turnTimer);
    turnTimer = later(() => {
      if (state.status === 'listening') {
        setNotice('info', 'Corté a los 30 segundos: Clawdin entiende mejor las frases cortas.');
        stopTalking();
      }
    }, MAX_TURN_MS);
    return true;
  }

  async function stopTalking() {
    if (state.status !== 'listening' || stopping) return;
    cancel(turnTimer);
    turnTimer = null;
    // La cola de la frase: unos ms más de micrófono antes de cerrar el turno.
    stopping = true;
    const run = connectRun;
    await new Promise((resolve) => later(resolve, RELEASE_TAIL_MS));
    stopping = false;
    if (run !== connectRun || state.status !== 'listening') return; // mientras tanto se cortó la charla
    setCapture(false);
    const last = chunker.flush();
    if (last) encodeFrame(last);
    if (turnFrames < MIN_TURN_FRAMES) {
      // Un toque sin hablar: no se pide respuesta (el próximo "listen start" limpia lo que llegó).
      setStatus('ready');
      setNotice('info', 'Muy cortito. Mantené apretado mientras hablás y soltá al terminar.');
      return;
    }
    turnHeard = false;
    setStatus('thinking');
    try {
      await encoder?.flush();
    } catch {
      // un error del codificador ya lo avisó su callback
    }
    await new Promise((resolve) => later(resolve, STOP_DELAY_MS));
    if (state.status !== 'thinking' || !ws) return;
    send({ type: 'listen', state: 'stop' });
    turnHeard = false; // lo que haya llegado mientras tanto era de antes
    waitAnswer(STT_TIMEOUT_MS, 'No te entendí. Probá de nuevo, un poquito más cerca del micrófono.');
  }

  function waitAnswer(ms, text) {
    cancel(answerTimer);
    answerTimer = later(() => {
      answerTimer = null;
      if (state.status === 'thinking') {
        setStatus('ready');
        setNotice('info', text);
        emit('no-answer');
      }
    }, ms);
  }

  // Apretar y soltar (botón, barra espaciadora o Enter).
  function press() {
    if (state.status === 'listening' && state.latched) {
      stopOnRelease = true;
      return;
    }
    stopOnRelease = false;
    if (startTalking()) pressAt = now();
  }

  function release() {
    if (stopOnRelease) {
      stopOnRelease = false;
      return stopTalking();
    }
    if (state.status !== 'listening') {
      if (capturing) setCapture(false); // no debería pasar (setStatus ya lo apaga), pero el micrófono no queda abierto
      return undefined;
    }
    if (state.latched) return undefined;
    if (now() - pressAt < MIN_PRESS_MS) {
      state.latched = true;
      emit('latched');
      return undefined;
    }
    return stopTalking();
  }

  /** Se perdió el botón (la pestaña se fue, el puntero se canceló): si estaba apretado, termina. */
  function cancelPress() {
    stopOnRelease = false;
    if (state.status === 'listening') return stopTalking();
    if (capturing) setCapture(false);
    return undefined;
  }

  /** Un clic sin puntero ni teclado (lector de pantalla): abre o cierra el micrófono. */
  function toggle() {
    if (state.status === 'listening') return stopTalking();
    if (startTalking()) {
      state.latched = true;
      emit('latched');
    }
    return undefined;
  }

  function sendText(text) {
    const clean = String(text ?? '').trim().slice(0, MAX_TYPED_TEXT);
    if (!clean || !['ready', 'thinking', 'speaking'].includes(state.status)) return false;
    if (state.status !== 'ready') interrupt();
    // El puente manda detrás una trama de silencio (los 2 s sordos de xiaozhi, voice_bridge.py).
    send({ type: 'listen', state: 'detect', text: clean });
    turnHeard = false;
    setNotice(null);
    setStatus('thinking');
    waitAnswer(ANSWER_TIMEOUT_MS, 'Clawdin no contestó. Probá de nuevo en un ratito.');
    return true;
  }

  // ------------------------------------------------------------ lo que llega

  function onSocketMessage(data) {
    if (typeof data !== 'string') {
      onAudio(data);
      return;
    }
    let message;
    try {
      message = JSON.parse(data);
    } catch {
      return;
    }
    if (!message || typeof message !== 'object') return;
    switch (message.type) {
      case 'hello':
        if (state.status === 'connecting') {
          cancel(helloTimer);
          helloTimer = null;
          setStatus('ready');
        }
        break;
      case 'stt':
        if (typeof message.text === 'string' && message.text.trim()) {
          addEntry('user', message.text.trim());
          // Lo que dijiste en el turno anterior puede llegar con el botón apretado (xiaozhi
          // procesa los mensajes de a uno y el ASR tarda): va a la charla, pero no cambia el estado.
          if (state.status === 'listening' || discarding) break;
          turnHeard = true;
          if (state.status !== 'speaking') setStatus('thinking');
          waitAnswer(REPLY_TIMEOUT_MS, 'Clawdin se quedó pensando y no contestó. Probá de nuevo.');
        }
        break;
      case 'llm':
        if (discarding || state.status === 'listening') break; // la emoción de una respuesta interrumpida
        if (typeof message.emotion === 'string') {
          state.emotion = message.emotion;
          emit('emotion');
        }
        break;
      case 'tts':
        onTts(message);
        break;
      default:
        break;
    }
  }

  // xiaozhi manda "tts start" apenas reconoce la frase (antes de que conteste Claude): la
  // cara sigue pensando hasta la primera frase o el primer audio.
  function onTts(message) {
    if (message.state === 'stop') {
      ttsDone = true;
      replyOpen = null;
      if (discarding) {
        // El que contesta nuestro abort: desde acá, lo que llegue es del turno nuevo.
        discarding = false;
        cancel(discardTimer);
        discardTimer = null;
        return;
      }
      if (state.status === 'listening') return;
      // Un stop viejo (se cruzó con el abort) no termina un turno que xiaozhi todavía no escuchó.
      if (state.status === 'thinking' && !turnHeard) return;
      cancel(answerTimer);
      answerTimer = null;
      if (state.status === 'thinking') setStatus('ready');
      else maybeFinishSpeaking();
      return;
    }
    if (discarding || state.status === 'listening') return; // de la respuesta interrumpida
    if (message.state === 'start') {
      ttsDone = false;
      replyOpen = null;
      turnHeard = true;
    } else if (message.state === 'sentence_start' && typeof message.text === 'string') {
      ttsDone = false;
      turnHeard = true;
      cancel(answerTimer);
      answerTimer = null;
      if (state.status === 'thinking') setStatus('speaking');
      appendReply(message.text);
    }
  }

  function onAudio(data) {
    // Lo que quedaba de una respuesta interrumpida.
    if (discarding || state.status === 'listening') return;
    if (!decoder || decoder.state === 'closed') {
      try {
        decoder = createDecoder();
      } catch {
        return;
      }
    }
    const bytes = data instanceof ArrayBuffer ? new Uint8Array(data) : new Uint8Array(data.buffer ?? data);
    if (!bytes.length) return;
    const chunk = new env.EncodedAudioChunk({
      type: 'key',
      timestamp: Math.round((decodedChunks * FRAME_MS * 1000)),
      data: bytes,
    });
    decodedChunks++;
    try {
      decoder.decode(chunk);
    } catch {
      decoder = null;
    }
    cancel(answerTimer);
    answerTimer = null;
    if (state.status === 'thinking') setStatus('speaking');
  }

  function maybeFinishSpeaking() {
    if (state.status !== 'speaking' || !ttsDone || playback?.busy) return;
    setStatus('ready');
  }

  function addEntry(role, text) {
    const entry = { id: nextEntryId++, role, text };
    state.transcript.push(entry);
    if (state.transcript.length > 200) state.transcript.splice(0, state.transcript.length - 200);
    emit('transcript');
    return entry;
  }

  function appendReply(text) {
    const clean = text.trim();
    if (!clean) return;
    if (replyOpen && state.transcript.includes(replyOpen)) {
      replyOpen.text = `${replyOpen.text} ${clean}`;
      emit('transcript');
    } else {
      replyOpen = addEntry('clawdin', clean);
    }
  }

  return {
    state,
    connect,
    disconnect,
    press,
    release,
    cancelPress,
    toggle,
    sendText,
    startTalking,
    stopTalking,
    clearTranscript() {
      state.transcript = [];
      replyOpen = null;
      emit('transcript');
    },
    destroy() {
      disconnect();
    },
    /** Para los tests: el WebSocket abierto. */
    get socket() {
      return ws;
    },
  };
}
