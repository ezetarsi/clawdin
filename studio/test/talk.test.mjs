// Sección Hablar: el motor (talk.js) con WebSocket, WebCodecs, Web Audio y
// getUserMedia de mentira, la vista (hablar.js) sin DOM y el WebSocket de
// mentira del servidor de desarrollo (con el WebSocket de verdad de Node).

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { test } from 'node:test';

import { ApiError } from '../js/api.js';
import { SECTIONS } from '../js/app.js';
import { ICONS } from '../js/pixel.js';
import { ROUTES } from '../js/router.js';
import {
  isConnected, limitsText, noticeLive, renderControls, renderNotice, renderTalkPage, statusText, talkButtonLabel,
} from '../js/sections/hablar.js';
import {
  ANSWER_TIMEOUT_MS, CLOSE_MESSAGES, closeMessage, createFaceDirector, createPlayback, createTalkSession, EMOTION_GESTURES,
  emotionGesture, encoderConfig, FRAME_SAMPLES, frameLevel, FrameChunker, HELLO_TIMEOUT_MS, MAX_TYPED_TEXT, micErrorMessage,
  MIN_PRESS_MS, RELEASE_TAIL_MS, Resampler, STATUS_GESTURES, STOP_DELAY_MS, STT_TIMEOUT_MS, talkSupport, voiceSocketUrl,
} from '../js/talk.js';
import { createDevVoice } from '../tools/dev_voice.mjs';
import {
  FakeAudioContext, FakeAudioDecoder, FakeAudioEncoder, FakeAudioWorkletNode, FakeWebSocket, fakeClock, fakeEnv,
  fakeMediaDevices, flush, resetFakes, tone,
} from './talk-fakes.mjs';

const TICKET = { ticket: 'ticket-de-prueba', expires_in: 30, path: '/api/voice/ws', max_seconds: 600, idle_seconds: 120 };

function fakeApi({ ticket = TICKET, error = null } = {}) {
  const calls = [];
  return {
    baseUrl: '/api',
    calls,
    async voiceTicket() {
      calls.push('ticket');
      if (error) throw error;
      return ticket;
    },
  };
}

function setup({ api = fakeApi(), env = {} } = {}) {
  resetFakes();
  const clock = fakeClock();
  const e = fakeEnv({ clock, ...env });
  const events = [];
  const session = createTalkSession({ api, env: e, onChange: (state, what) => events.push([what, state.status]) });
  return { session, env: e, clock, api, events, state: session.state };
}

/** Conecta y deja la charla lista (con el saludo de xiaozhi). */
async function connected(options) {
  const t = setup(options);
  await t.session.connect();
  const ws = FakeWebSocket.last;
  ws.open();
  ws.receive({ type: 'hello', transport: 'websocket', session_id: 's1' });
  assert.equal(t.state.status, 'ready');
  return { ...t, ws };
}

// Desde que soltás hasta el "listen stop": la cola del micrófono y el respiro para xiaozhi.
const AFTER_RELEASE_MS = RELEASE_TAIL_MS + STOP_DELAY_MS + 10;

/** Mantener apretado `ms` hablando (un tono) y soltar. */
async function speak(t, ms) {
  t.session.press();
  const worklet = FakeAudioWorkletNode.last;
  const step = 60;
  for (let elapsed = 0; elapsed < ms; elapsed += step) {
    worklet.feed(tone(step, worklet.context.sampleRate));
    await t.clock.advance(step);
  }
  const done = t.session.release();
  await t.clock.advance(AFTER_RELEASE_MS);
  await done;
}

// ---------------------------------------------------------------- piezas sueltas

test('qué hace falta: página segura, micrófono, WebCodecs, Web Audio y WebSocket', () => {
  assert.deepEqual(talkSupport(fakeEnv()), []);
  const empty = talkSupport({ isSecureContext: false });
  assert.deepEqual(empty.map((p) => p.id), ['insecure', 'mic', 'webcodecs', 'webaudio', 'websocket']);
  assert.match(empty[0].message, /https.*localhost/);
  const noEncoder = talkSupport(fakeEnv({ AudioEncoder: undefined }));
  assert.equal(noEncoder.length, 1);
  assert.match(noEncoder[0].message, /AudioEncoder.*Chrome o Edge/);
});

test('Opus a 16 kHz mono en tramas de 60 ms', () => {
  assert.equal(FRAME_SAMPLES, 960);
  assert.deepEqual(encoderConfig(), { codec: 'opus', sampleRate: 16000, numberOfChannels: 1, bitrate: 24000, opus: { format: 'opus', frameDuration: 60000 } });
});

test('URL del WebSocket: mismo origen, wss con https y el ticket en la query', () => {
  assert.equal(voiceSocketUrl(new URL('https://clawdin.example.com/#/hablar'), '/api', 'a b+c'),
    'wss://clawdin.example.com/api/voice/ws?ticket=a+b%2Bc');
  assert.equal(voiceSocketUrl(new URL('http://127.0.0.1:5190/'), '/api/', 'x'), 'ws://127.0.0.1:5190/api/voice/ws?ticket=x');
  assert.equal(voiceSocketUrl(new URL('https://h.example/studio/'), 'api', 'x'), 'wss://h.example/studio/api/voice/ws?ticket=x');
});

test('remuestreo de 48 kHz a 16 kHz, continuo entre bloques', () => {
  const r = new Resampler(48000, 16000);
  const ramp = Float32Array.from({ length: 4800 }, (_, i) => i / 4800);
  const out = [];
  for (let i = 0; i < ramp.length; i += 128) out.push(...r.process(ramp.subarray(i, i + 128)));
  assert.ok(Math.abs(out.length - 1600) <= 1, `${out.length} muestras`);
  for (let i = 1; i < out.length; i++) assert.ok(Math.abs(out[i] - out[i - 1] - 3 / 4800) < 1e-6, `salto en ${i}`);
  const same = new Resampler(16000, 16000);
  const block = new Float32Array([1, 2, 3]);
  assert.equal(same.process(block), block);
  assert.equal(new Resampler(44100, 16000).process(new Float32Array(0)).length, 0);
});

test('tramas de 960 muestras; la última se completa con silencio', () => {
  const chunker = new FrameChunker();
  assert.equal(chunker.push(new Float32Array(500).fill(0.5)).length, 0);
  const frames = chunker.push(new Float32Array(500).fill(0.5));
  assert.equal(frames.length, 1);
  assert.equal(frames[0].length, 960);
  const last = chunker.flush();
  assert.equal(last.length, 960);
  assert.equal(last[39], 0.5);
  assert.equal(last[40], 0);
  assert.equal(chunker.flush(), null);
});

test('medidor: silencio en 0, hablar fuerte cerca de 1', () => {
  assert.equal(frameLevel(new Float32Array(960)), 0);
  assert.ok(frameLevel(tone(60, 16000, 0.5)) > 0.8);
  assert.ok(frameLevel(tone(60, 16000, 0.01)) < 0.5);
});

test('cola de reproducción: sin huecos, con colchón al arrancar, y se puede cortar', () => {
  const ctx = new FakeAudioContext();
  let idle = 0;
  const playback = createPlayback(ctx, { lead: 0.1, onIdle: () => idle++ });
  const chunk = new Float32Array(1440);
  playback.enqueue(chunk, 24000);
  playback.enqueue(chunk, 24000);
  playback.enqueue(chunk, 24000);
  assert.deepEqual(ctx.sources.map((s) => Number(s.startAt.toFixed(3))), [0.1, 0.16, 0.22]);
  assert.ok(playback.busy);
  assert.ok(Math.abs(playback.pending - 0.28) < 1e-9);
  ctx.play(0.2);
  assert.ok(playback.busy && idle === 0);
  ctx.play(0.1);
  assert.equal(idle, 1);
  assert.ok(!playback.busy);
  // Después de vaciarse, vuelve el colchón.
  playback.enqueue(chunk, 24000);
  assert.ok(Math.abs(ctx.sources[3].startAt - (ctx.currentTime + 0.1)) < 1e-9);
  playback.enqueue(chunk, 24000);
  playback.stop();
  assert.ok(ctx.sources.slice(3).every((s) => s.stopped));
  assert.ok(!playback.busy);
});

test('cierres del puente: cada código tiene su explicación', () => {
  for (const code of [4000, 4400, 4408, 4409, 4410, 4502, 4503, 1001, 1006, 1009]) assert.ok(CLOSE_MESSAGES[code], code);
  assert.match(closeMessage(4502), /servidor de voz.*claves/);
  assert.match(closeMessage(4999), /código 4999/);
  assert.match(micErrorMessage({ name: 'NotAllowedError' }), /candado.*Permitir/);
  assert.match(micErrorMessage({ name: 'NotFoundError' }), /ningún micrófono/);
  assert.match(micErrorMessage({ name: 'NotReadableError' }), /otro programa/);
});

// ---------------------------------------------------------------- la cara

test('emociones: la misma tabla que el director del firmware', () => {
  const source = readFileSync(new URL('../../firmware/clawdin/director/gesture_director.cc', import.meta.url), 'utf8');
  const start = source.indexOf('// Emotions from the LLM');
  const end = source.indexOf('return;  // sleepy', start);
  assert.ok(start > 0 && end > start, 'cambió GestureDirector::OnEmotion');
  const block = source.slice(start, end);
  const snake = (name) => name.replace(/^k/, '').replace(/([a-z])([A-Z])/g, '$1_$2').toLowerCase();
  const fromFirmware = {};
  for (const m of block.matchAll(/if \(((?:[^{])+?)\) \{([^}]*)\}/g)) {
    const names = [...m[1].matchAll(/Eq\(emotion, "([a-z_]+)"\)/g)].map((x) => x[1]);
    const base = /base = gid::(k\w+);/.exec(m[2])?.[1];
    const oneShot = /one_shot = gid::(k\w+);/.exec(m[2])?.[1];
    for (const name of names) {
      fromFirmware[name] = { ...(base ? { base: snake(base) } : {}), ...(oneShot ? { oneShot: snake(oneShot) } : {}) };
    }
  }
  assert.ok(Object.keys(fromFirmware).length >= 15, Object.keys(fromFirmware).join(','));
  assert.deepEqual(EMOTION_GESTURES, fromFirmware);
  assert.equal(emotionGesture('sleepy'), null);
  // Todos los gestos existen en la cara del Studio.
  const face = readFileSync(new URL('../face/face.js', import.meta.url), 'utf8');
  const gestures = new Set([...face.matchAll(/id:'([a-z_]+)'/g)].map((m) => m[1]));
  const used = [...Object.values(EMOTION_GESTURES).flatMap((g) => Object.values(g)), ...Object.values(STATUS_GESTURES), 'no_entendi'];
  for (const id of used) assert.ok(gestures.has(id), `la cara no tiene ${id}`);
});

test('cara: escucha, piensa, habla con la emoción un rato y vuelve a "hablando"', async () => {
  const clock = fakeClock();
  const shown = [];
  const director = createFaceDirector({ setGesture: (id) => shown.push(id) }, clock);
  director.status('ready');
  director.status('listening');
  director.status('thinking');
  director.emotion('happy'); // llega antes de la primera frase
  director.status('speaking');
  assert.deepEqual(shown, ['reposo', 'escuchando', 'pensando', 'contento']);
  await clock.advance(2600);
  assert.equal(shown.at(-1), 'hablando');
  // Una risa: gesto de una vez, y el fondo se manda de nuevo al terminar.
  director.emotion('laughing');
  assert.deepEqual(shown.slice(-2), ['contento', 'risa']);
  director.status('ready'); // termina de hablar durante la risa: espera
  assert.equal(shown.at(-1), 'risa');
  await clock.advance(3100);
  assert.equal(shown.at(-1), 'reposo');
  director.oneShot('no_entendi');
  assert.equal(shown.at(-1), 'no_entendi');
  director.destroy();
  assert.equal(clock.pending(), 0);
});

test('cara con movimiento reducido: sin gestos de una vez y la emoción queda quieta', async () => {
  const clock = fakeClock();
  const shown = [];
  const director = createFaceDirector({ setGesture: (id) => shown.push(id) }, { ...clock, reducedMotion: true });
  director.status('speaking');
  director.emotion('laughing');
  director.emotion('surprised');
  await clock.advance(10_000);
  assert.deepEqual(shown, ['hablando', 'contento']);
  director.oneShot('no_entendi');
  assert.deepEqual(shown, ['hablando', 'contento']);
});

// ---------------------------------------------------------------- la charla

test('conectar: permiso del micrófono, worklet, Opus, ticket, WebSocket y saludo', async () => {
  const t = setup();
  const pending = t.session.connect();
  assert.equal(t.state.status, 'connecting');
  await pending;
  const mic = t.env.mediaDevices;
  assert.equal(mic.calls.length, 1);
  assert.deepEqual(mic.calls[0].audio, { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true });
  assert.equal(mic.tracks[0].enabled, false, 'la pista queda apagada hasta que apretás');
  const [capture, playback] = FakeAudioContext.instances;
  assert.equal(capture.sampleRate, 16000);
  assert.deepEqual(capture.modules, ['js/talk-worklet.js']);
  assert.equal(FakeAudioWorkletNode.last.name, 'clawdin-capture');
  assert.equal(FakeAudioWorkletNode.last.options.channelCountMode, 'explicit', 'un micrófono estéreo se mezcla a mono');
  assert.deepEqual(FakeAudioWorkletNode.last.port.posted, [], 'el worklet arranca callado');
  assert.ok(playback, 'un contexto aparte para reproducir');
  assert.deepEqual(FakeAudioEncoder.last.config, encoderConfig());
  assert.deepEqual(FakeAudioDecoder.last.config, { codec: 'opus', sampleRate: 24000, numberOfChannels: 1 });
  assert.deepEqual(t.api.calls, ['ticket']);
  const ws = FakeWebSocket.last;
  assert.equal(ws.url, 'wss://clawdin.example.com/api/voice/ws?ticket=ticket-de-prueba');
  assert.equal(ws.binaryType, 'arraybuffer');
  ws.open();
  assert.deepEqual(ws.sent, [{ type: 'hello', version: 1, transport: 'websocket', features: {}, audio_params: { format: 'opus', sample_rate: 16000, channels: 1, frame_duration: 60 } }]);
  assert.equal(t.state.status, 'connecting', 'espera el saludo del server');
  ws.receive({ type: 'hello', session_id: 's1' });
  assert.equal(t.state.status, 'ready');
  assert.deepEqual(t.state.limits, { max_seconds: 600, idle_seconds: 120 });
});

test('mantener apretado: listen start, tramas de 60 ms en orden y listen stop al final', async () => {
  const t = await connected();
  const track = t.env.mediaDevices.tracks[0];
  t.session.press();
  assert.equal(t.state.status, 'listening');
  assert.equal(track.enabled, true);
  assert.equal(t.ws.sent.at(-1).type, 'listen');
  assert.deepEqual(t.ws.sent.at(-1), { type: 'listen', state: 'start', mode: 'manual' });
  const worklet = FakeAudioWorkletNode.last;
  worklet.feed(tone(500));
  await t.clock.advance(MIN_PRESS_MS + 200);
  assert.ok(t.state.level > 0, 'el medidor se movió');
  assert.deepEqual(worklet.port.posted, [{ capture: true }]);
  const releasing = t.session.release();
  assert.equal(t.state.status, 'listening', 'la cola de la frase todavía entra');
  assert.equal(track.enabled, true);
  await t.clock.advance(RELEASE_TAIL_MS);
  assert.equal(t.state.status, 'thinking');
  assert.equal(track.enabled, false);
  assert.deepEqual(worklet.port.posted, [{ capture: true }, { capture: false }]);
  await t.clock.advance(STOP_DELAY_MS + 10);
  await releasing;
  const encoded = FakeAudioEncoder.last.encoded;
  assert.equal(encoded.length, 9, '500 ms = 8 tramas enteras y una completada con silencio');
  assert.ok(encoded.every((e) => e.frames === 960 && e.sampleRate === 16000 && e.format === 'f32-planar'));
  assert.deepEqual(encoded.map((e) => e.timestamp), encoded.map((_, i) => i * 60000));
  assert.deepEqual(t.ws.summary().slice(1), ['listen:start', ...encoded.map((_, i) => `bin:${40 + (i % 7)}`), 'listen:stop']);
  assert.equal(t.state.level, 0);
});

test('micrófono a 48 kHz (sin contexto de 16 kHz): se remuestrea igual', async () => {
  resetFakes();
  const t = setup();
  FakeAudioContext.rejectSampleRate = true;
  await t.session.connect();
  FakeWebSocket.last.open();
  FakeWebSocket.last.receive({ type: 'hello' });
  assert.equal(FakeAudioContext.instances[0].sampleRate, 48000);
  await speak({ ...t, ws: FakeWebSocket.last }, 480);
  assert.equal(FakeAudioEncoder.last.encoded.length, 8);
  assert.equal(FakeWebSocket.last.sent.at(-1).state, 'stop');
});

test('un toque corto deja el micrófono abierto hasta el próximo toque', async () => {
  const t = await connected();
  t.session.press();
  await t.clock.advance(100);
  t.session.release();
  assert.equal(t.state.status, 'listening');
  assert.equal(t.state.latched, true);
  assert.match(statusText(t.state), /Tocá el botón/);
  FakeAudioWorkletNode.last.feed(tone(600));
  await t.clock.advance(1000);
  t.session.press(); // el segundo toque
  assert.equal(t.state.status, 'listening');
  const done = t.session.release();
  await t.clock.advance(AFTER_RELEASE_MS);
  await done;
  assert.equal(t.ws.sent.at(-1).state, 'stop');
  assert.equal(t.state.status, 'thinking');
});

test('un clic de lector de pantalla abre y cierra el micrófono', async () => {
  const t = await connected();
  t.session.toggle();
  assert.equal(t.state.status, 'listening');
  assert.equal(t.state.latched, true);
  FakeAudioWorkletNode.last.feed(tone(400));
  const done = t.session.toggle();
  await t.clock.advance(AFTER_RELEASE_MS);
  await done;
  assert.equal(t.ws.sent.at(-1).state, 'stop');
});

test('muy cortito: no se pide respuesta', async () => {
  const t = await connected();
  t.session.press();
  FakeAudioWorkletNode.last.feed(tone(120));
  await t.clock.advance(MIN_PRESS_MS + 50);
  const done = t.session.release();
  await t.clock.advance(RELEASE_TAIL_MS + 10);
  await done;
  assert.equal(t.state.status, 'ready');
  assert.match(t.state.notice.text, /Muy cortito/);
  assert.ok(!t.ws.summary().includes('listen:stop'));
});

test('a los 30 segundos corta solo', async () => {
  const t = await connected();
  t.session.press();
  FakeAudioWorkletNode.last.feed(tone(1000));
  await t.clock.advance(MIN_PRESS_MS + 10);
  await t.clock.advance(30_000 + AFTER_RELEASE_MS);
  assert.equal(t.state.status, 'thinking');
  assert.equal(t.ws.sent.at(-1).state, 'stop');
  assert.match(t.state.notice.text, /30 segundos/);
});

test('la respuesta: texto reconocido, emoción, frases, audio sin cortes y vuelta a "listo"', async () => {
  const t = await connected();
  await speak(t, 600);
  t.ws.receive({ type: 'stt', text: '¿Qué hora es en Japón?' });
  t.ws.receive({ type: 'tts', state: 'start' });
  assert.equal(t.state.status, 'thinking', 'tts start llega antes de que conteste Claude');
  t.ws.receive({ type: 'llm', text: '🤔', emotion: 'thinking' });
  assert.equal(t.state.emotion, 'thinking');
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: 'Uy, la hora de Japón no la sé,' });
  assert.equal(t.state.status, 'speaking');
  for (let i = 0; i < 5; i++) t.ws.receiveBinary(new Uint8Array(30).fill(i + 1));
  await flush();
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: 'pero acá son las tres.' });
  assert.deepEqual(t.state.transcript.map((e) => [e.role, e.text]), [
    ['user', '¿Qué hora es en Japón?'],
    ['clawdin', 'Uy, la hora de Japón no la sé, pero acá son las tres.'],
  ]);
  const decoder = FakeAudioDecoder.last;
  assert.equal(decoder.decoded.length, 5);
  assert.deepEqual(decoder.decoded.map((c) => c.timestamp), [0, 60000, 120000, 180000, 240000]);
  assert.deepEqual([...decoder.decoded[2].data.slice(0, 2)], [3, 3]);
  const playbackCtx = FakeAudioContext.instances[1];
  const starts = playbackCtx.sources.map((s) => s.startAt);
  for (let i = 1; i < starts.length; i++) assert.ok(Math.abs(starts[i] - starts[i - 1] - 0.06) < 1e-9, 'sin huecos');
  t.ws.receive({ type: 'tts', state: 'stop' });
  assert.equal(t.state.status, 'speaking', 'todavía suena lo que quedó en la cola');
  playbackCtx.play(1);
  assert.equal(t.state.status, 'ready');
  assert.equal(t.state.emotion, null);
  // La próxima respuesta va en otra entrada.
  t.session.sendText('contame un chiste');
  t.ws.receive({ type: 'stt', text: 'contame un chiste' });
  t.ws.receive({ type: 'tts', state: 'start' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¿Qué hace un cangrejo en la compu?' });
  t.ws.receive({ type: 'tts', state: 'stop' });
  assert.equal(t.state.status, 'ready', 'sin audio (servidor de desarrollo) termina con el stop');
  assert.equal(t.state.transcript.length, 4);
});

test('apretar mientras habla lo interrumpe (abort) y empieza a escuchar', async () => {
  const t = await connected();
  t.session.sendText('hola');
  t.ws.receive({ type: 'stt', text: 'hola' });
  t.ws.receive({ type: 'tts', state: 'start' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¡Hola! Te cuento una historia muy larga' });
  t.ws.receiveBinary(new Uint8Array(20));
  await flush();
  const playbackCtx = FakeAudioContext.instances[1];
  assert.equal(playbackCtx.sources.length, 1);
  t.session.press();
  assert.deepEqual(t.ws.summary().slice(-2), ['abort', 'listen:start']);
  assert.ok(playbackCtx.sources[0].stopped, 'cortó lo que sonaba');
  assert.equal(t.state.status, 'listening');
  // Lo que llegue tarde de esa respuesta no suena.
  t.ws.receiveBinary(new Uint8Array(20));
  await flush();
  assert.equal(playbackCtx.sources.length, 1);
});

test('escribir en vez de hablar: listen detect con el texto, recortado', async () => {
  const t = await connected();
  assert.equal(t.session.sendText('   '), false);
  assert.equal(t.session.sendText('  hola  '), true);
  assert.deepEqual(t.ws.sent.at(-1), { type: 'listen', state: 'detect', text: 'hola' });
  assert.equal(t.state.status, 'thinking');
  t.session.sendText('x'.repeat(500));
  assert.equal(t.ws.sent.at(-1).text.length, MAX_TYPED_TEXT);
});

test('si no llega respuesta, vuelve a "listo" y avisa', async () => {
  const t = await connected();
  await speak(t, 600);
  assert.equal(t.state.status, 'thinking');
  await t.clock.advance(STT_TIMEOUT_MS - 200);
  assert.equal(t.state.status, 'thinking');
  await t.clock.advance(300);
  assert.equal(t.state.status, 'ready', 'sin stt a los 8 s, no entendió');
  assert.match(t.state.notice.text, /No te entendí/);
  assert.ok(t.events.some(([what]) => what === 'no-answer'));
});

test('el server no saluda: se corta con un aviso', async () => {
  const t = setup();
  await t.session.connect();
  FakeWebSocket.last.open();
  await t.clock.advance(HELLO_TIMEOUT_MS + 100);
  assert.equal(t.state.status, 'off');
  assert.match(t.state.notice.text, /no contestó el saludo/);
  assert.ok(t.env.mediaDevices.tracks[0].stopped, 'soltó el micrófono');
});

test('errores: micrófono negado, sin micrófono, ticket rechazado, conexión que no abre', async () => {
  let t = setup({ env: { mediaDevices: fakeMediaDevices({ error: Object.assign(new Error('denied'), { name: 'NotAllowedError' }) }) } });
  await t.session.connect();
  assert.equal(t.state.status, 'off');
  assert.equal(t.state.notice.kind, 'error');
  assert.match(t.state.notice.text, /candado/);
  assert.ok(FakeAudioContext.instances.every((ctx) => ctx.state === 'closed'), 'cerró los contextos de audio');
  assert.deepEqual(t.api.calls, [], 'sin micrófono no pide ticket');

  t = setup({ env: { mediaDevices: fakeMediaDevices({ error: Object.assign(new Error('x'), { name: 'NotFoundError' }) }) } });
  await t.session.connect();
  assert.match(t.state.notice.text, /ningún micrófono/);

  const busy = new ApiError('Hay un conflicto', { status: 409, detail: 'Ya hay una charla abierta desde otra pestaña o navegador.' });
  t = setup({ api: fakeApi({ error: busy }) });
  await t.session.connect();
  assert.equal(t.state.status, 'off');
  assert.match(t.state.notice.text, /otra pestaña/);
  assert.ok(t.env.mediaDevices.tracks[0].stopped);
  assert.equal(FakeAudioEncoder.last.state, 'closed');

  t = setup();
  await t.session.connect();
  FakeWebSocket.last.serverClose(1006);
  assert.equal(t.state.status, 'off');
  assert.match(t.state.notice.text, /No pude abrir la conexión de voz/);
});

test('el puente corta: se explica por qué y se suelta todo', async () => {
  const t = await connected();
  t.ws.serverClose(4408);
  assert.equal(t.state.status, 'off');
  assert.equal(t.state.notice.kind, 'info');
  assert.match(t.state.notice.text, /sin que nadie hablara/);
  assert.ok(t.env.mediaDevices.tracks[0].stopped);
  assert.ok(FakeAudioContext.instances.every((ctx) => ctx.state === 'closed'));
  const u = await connected();
  u.ws.serverClose(4502);
  assert.equal(u.state.notice.kind, 'error');
  assert.match(u.state.notice.text, /servidor de voz/);
});

test('navegador sin WebCodecs u Opus: avisa y no abre nada', async () => {
  let t = setup({ env: { AudioEncoder: undefined } });
  await t.session.connect();
  assert.equal(t.state.status, 'off');
  assert.match(t.state.notice.text, /WebCodecs/);
  assert.deepEqual(t.env.mediaDevices.calls, []);

  t = setup();
  FakeAudioEncoder.supported = false;
  await t.session.connect();
  assert.equal(t.state.status, 'off');
  assert.match(t.state.notice.text, /codificar Opus/);
  assert.deepEqual(t.env.mediaDevices.calls, []);
});

test('terminar: cierra el WebSocket, el micrófono, el audio y los códecs, sin aviso de error', async () => {
  const t = await connected();
  t.session.disconnect();
  assert.equal(t.state.status, 'off');
  assert.equal(t.state.notice, null);
  assert.deepEqual(t.ws.closedWith, { code: 1000, reason: 'bye' });
  assert.ok(t.env.mediaDevices.tracks[0].stopped);
  assert.ok(FakeAudioContext.instances.every((ctx) => ctx.state === 'closed'));
  assert.equal(FakeAudioEncoder.last.state, 'closed');
  assert.equal(FakeAudioDecoder.last.state, 'closed');
  assert.equal(t.clock.pending(), 0, 'sin timers colgados');
});

test('terminar mientras pide permiso: el micrófono que llega tarde se suelta', async () => {
  let resolveMic;
  const track = { enabled: true, stopped: false, stop() { this.stopped = true; } };
  const mediaDevices = { getUserMedia: () => new Promise((resolve) => { resolveMic = resolve; }) };
  const t = setup({ env: { mediaDevices } });
  const pending = t.session.connect();
  await flush();
  t.session.disconnect();
  assert.equal(t.state.status, 'off');
  t.session.connect(); // no arranca otra mientras la primera no termina
  resolveMic({ getAudioTracks: () => [track], getTracks: () => [track] });
  await pending;
  assert.equal(track.stopped, true);
  assert.equal(t.state.status, 'off');
  assert.equal(FakeWebSocket.instances.length, 0);
});

// ---------------------------------------------------------------- carreras con el server

test('al soltar, la cola de la frase (lo que sigue llegando del micrófono) entra antes del listen stop', async () => {
  const t = await connected();
  const worklet = FakeAudioWorkletNode.last;
  t.session.press();
  worklet.feed(tone(480));
  await t.clock.advance(MIN_PRESS_MS + 100);
  const done = t.session.release();
  worklet.feed(tone(180)); // la última sílaba, todavía en camino por el AudioWorklet
  await t.clock.advance(AFTER_RELEASE_MS);
  await done;
  assert.equal(FakeAudioEncoder.last.encoded.length, 11, '660 ms = 11 tramas: la cola no se pierde');
  const summary = t.ws.summary();
  assert.equal(summary.at(-1), 'listen:stop');
  assert.equal(summary.filter((m) => m.startsWith('bin:')).length, 11);
});

test('el stt del turno anterior con el botón apretado no deja el micrófono abierto', async () => {
  const t = await connected();
  await speak(t, 600); // xiaozhi está con el ASR de esta frase
  const track = t.env.mediaDevices.tracks[0];
  const worklet = FakeAudioWorkletNode.last;
  t.session.press(); // otra vez, antes de que conteste
  assert.deepEqual(t.ws.summary().slice(-2), ['abort', 'listen:start']);
  // xiaozhi procesa de a uno: primero termina el ASR viejo, después el abort.
  t.ws.receive({ type: 'stt', text: 'lo de antes' });
  t.ws.receive({ type: 'tts', state: 'start' });
  t.ws.receive({ type: 'llm', text: '😊', emotion: 'happy' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: 'respuesta vieja' });
  t.ws.receiveBinary(new Uint8Array(20));
  t.ws.receive({ type: 'tts', state: 'stop' }); // el que contesta el abort
  assert.equal(t.state.status, 'listening', 'sigue escuchando');
  assert.equal(t.state.emotion, null);
  assert.equal(track.enabled, true);
  for (let i = 0; i < 10; i++) {
    worklet.feed(tone(60));
    await t.clock.advance(60);
  }
  const done = t.session.release();
  await t.clock.advance(AFTER_RELEASE_MS);
  await done;
  assert.equal(t.state.status, 'thinking');
  assert.equal(track.enabled, false, 'al soltar se apaga la pista');
  assert.equal(worklet.capturing, false);
  // Un bloque perdido del worklet después de soltar no sale.
  const sent = t.ws.sent.length;
  worklet.port.onmessage({ data: tone(600) });
  await t.clock.advance(600);
  assert.equal(t.ws.sent.length, sent);
  assert.equal(t.ws.summary().filter((m) => m === 'listen:stop').length, 2);
  assert.equal(FakeAudioContext.instances[1].sources.length, 0, 'la respuesta vieja no suena');
  assert.deepEqual(t.state.transcript.map((e) => [e.role, e.text]), [['user', 'lo de antes']]);
  // Y el turno nuevo sigue como siempre.
  t.ws.receive({ type: 'stt', text: 'lo de ahora' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: 'Te contesto.' });
  assert.equal(t.state.status, 'speaking');
});

test('escribir mientras habla: lo viejo no suena y el stop del abort no cierra la pregunta nueva', async () => {
  const t = await connected();
  t.session.sendText('hola');
  t.ws.receive({ type: 'stt', text: 'hola' });
  t.ws.receive({ type: 'tts', state: 'start' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¡Hola! Te cuento algo largo' });
  t.ws.receiveBinary(new Uint8Array(20));
  await flush();
  const playbackCtx = FakeAudioContext.instances[1];
  assert.equal(playbackCtx.sources.length, 1);
  assert.equal(t.state.status, 'speaking');

  assert.equal(t.session.sendText('mejor contame un chiste'), true);
  assert.deepEqual(t.ws.summary().slice(-2), ['abort', 'listen:detect']);
  assert.ok(playbackCtx.sources[0].stopped);
  // Lo que ya venía en camino de la respuesta vieja.
  t.ws.receiveBinary(new Uint8Array(20));
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: 'que sigue y sigue' });
  await flush();
  assert.equal(playbackCtx.sources.length, 1, 'no suena');
  assert.equal(t.state.status, 'thinking');
  t.ws.receive({ type: 'tts', state: 'stop' }); // contesta el abort
  assert.equal(t.state.status, 'thinking', 'sigue esperando la respuesta nueva');
  assert.equal(t.state.notice, null);
  // La respuesta nueva.
  t.ws.receive({ type: 'stt', text: 'mejor contame un chiste' });
  t.ws.receive({ type: 'tts', state: 'start' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¿Qué hace un cangrejo en la compu?' });
  t.ws.receiveBinary(new Uint8Array(20));
  await flush();
  assert.equal(playbackCtx.sources.length, 2);
  assert.equal(t.state.status, 'speaking');
  assert.deepEqual(t.state.transcript.map((e) => e.text), ['hola', '¡Hola! Te cuento algo largo', 'mejor contame un chiste',
    '¿Qué hace un cangrejo en la compu?']);
});

test('un stop que se cruzó con el abort tampoco cierra la pregunta escrita', async () => {
  const t = await connected();
  t.session.sendText('hola');
  t.ws.receive({ type: 'stt', text: 'hola' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¡Hola!' });
  t.ws.receiveBinary(new Uint8Array(20));
  await flush();
  t.session.sendText('¿y qué hora es?');
  t.ws.receive({ type: 'tts', state: 'stop' }); // la respuesta vieja terminó sola, justo
  t.ws.receive({ type: 'tts', state: 'stop' }); // y éste contesta el abort
  assert.equal(t.state.status, 'thinking');
  await t.clock.advance(ANSWER_TIMEOUT_MS + 100);
  assert.equal(t.state.status, 'ready', 'sin respuesta, avisa a su tiempo');
  assert.match(t.state.notice.text, /no contestó/);
});

test('interrumpir apretando: lo que el decodificador tenía pendiente no suena', async () => {
  const t = await connected();
  t.session.sendText('hola');
  t.ws.receive({ type: 'stt', text: 'hola' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¡Hola!' });
  t.ws.receiveBinary(new Uint8Array(20)); // el AudioDecoder lo saca después (una microtarea)
  const first = FakeAudioDecoder.last;
  t.session.press();
  await flush();
  assert.equal(FakeAudioContext.instances[1].sources.length, 0);
  assert.equal(first.state, 'closed', 'se descartó el decodificador');
  // Después del stop del abort y del turno nuevo, se arma otro.
  t.ws.receive({ type: 'tts', state: 'stop' });
  await speak(t, 600);
  t.ws.receive({ type: 'stt', text: 'otra' });
  t.ws.receiveBinary(new Uint8Array(20));
  await flush();
  assert.notEqual(FakeAudioDecoder.last, first);
  assert.equal(FakeAudioContext.instances[1].sources.length, 1);
});

test('si el abort nunca se contesta, al rato se deja de tirar lo que llega', async () => {
  const t = await connected();
  t.session.sendText('hola');
  t.ws.receive({ type: 'stt', text: 'hola' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¡Hola!' });
  t.session.sendText('chau');
  await t.clock.advance(5_100);
  t.ws.receive({ type: 'stt', text: 'chau' });
  t.ws.receive({ type: 'tts', state: 'sentence_start', text: '¡Chau!' });
  assert.equal(t.state.status, 'speaking');
});

test('se desenchufa el micrófono: se corta la charla y se explica', async () => {
  const t = await connected();
  t.env.mediaDevices.tracks[0].end();
  assert.equal(t.state.status, 'off');
  assert.equal(t.state.notice.kind, 'error');
  assert.match(t.state.notice.text, /Se desconectó el micrófono/);
  assert.equal(t.ws.closedWith.code, 1000);
  // Terminar a mano no cuenta como desenchufar (stop() no dispara "ended").
  const u = await connected();
  u.session.disconnect();
  assert.equal(u.state.notice, null);
});

// ---------------------------------------------------------------- la vista

test('vista: página, estados y botón accesibles', () => {
  const page = String(renderTalkPage());
  assert.match(page, /<h1 tabindex="-1">Hablar<\/h1>/);
  assert.match(page, /role="status" aria-live="polite" data-region="talk-status"/);
  assert.match(page, /data-region="talk-notice" aria-live="polite" aria-atomic="true"><\/div>/, 'la región del aviso ya está, vacía');
  assert.match(page, /10 minutos cada una y se corta sola después de 2 minutos sin hablar/);
  assert.match(page, /<ol class="talk-log" role="log" aria-live="polite"/);
  assert.match(page, /<iframe class="face-frame talk-face" src="face\/index.html\?compacto=1&amp;gesto=reposo/);
  assert.match(page, /maxlength="300"/);
  assert.match(page, /Privacidad/);
  const blocked = String(renderTalkPage({ problems: [{ id: 'webcodecs', message: 'Sin <WebCodecs>' }] }));
  assert.match(blocked, /role="alert"/);
  assert.match(blocked, /Sin &lt;WebCodecs&gt;/);

  const off = String(renderControls({ status: 'off', level: 0 }));
  assert.match(off, /data-action="connect"/);
  assert.match(off, /permiso para usar el micrófono/);
  assert.match(String(renderControls({ status: 'connecting', level: 0 })), /disabled[\s\S]*Conectando/);
  assert.match(String(renderControls({ status: 'off', level: 0 }, { problems: [{}] })), /disabled/);
  const ready = String(renderControls({ status: 'ready', level: 0 }));
  assert.match(ready, /<button type="button" class="talk-button" data-talk data-status="ready" aria-pressed="false"/);
  assert.match(ready, /<meter id="talk-meter"/);
  assert.match(ready, /data-action="hangup"/);
  assert.match(String(renderControls({ status: 'listening', level: 0.5 })), /aria-pressed="true"[\s\S]*value="0.50"/);

  assert.equal(isConnected({ status: 'speaking' }), true);
  assert.equal(isConnected({ status: 'connecting' }), false);
  for (const status of ['off', 'connecting', 'ready', 'listening', 'thinking', 'speaking']) assert.ok(statusText({ status }).length > 10, status);
  assert.equal(talkButtonLabel({ status: 'listening', latched: false }), 'Soltá para terminar');
  assert.equal(talkButtonLabel({ status: 'speaking' }), 'Interrumpir y hablar');
  assert.match(String(renderNotice({ kind: 'error', text: '<b>x</b>' })), /notice-error small"><p>&lt;b&gt;x/);
  assert.doesNotMatch(String(renderNotice({ kind: 'info', text: 'x' })), /role=/, 'la región viva es el contenedor');
  assert.equal(noticeLive({ kind: 'error' }), 'assertive');
  assert.equal(noticeLive({ kind: 'info' }), 'polite');
  assert.equal(String(renderNotice(null)), '');
  assert.match(limitsText({ max_seconds: 300, idle_seconds: 45 }), /5 minutos cada una .* 45 segundos sin hablar/);
  assert.match(limitsText({ max_seconds: 600, idle_seconds: 60 }), /1 minuto sin hablar/);
});

test('menú: Hablar con su ícono, entre las secciones de la v1', () => {
  const route = ROUTES.find((r) => r.id === 'hablar');
  assert.deepEqual(route, { id: 'hablar', path: '/hablar', label: 'Hablar', icon: 'mic', group: 'v1' });
  assert.ok(ICONS.mic.every((row) => row.length === 8) && ICONS.mic.length === 8);
  assert.equal(typeof SECTIONS.hablar, 'function');
});

// ---------------------------------------------------------------- servidor de desarrollo

test('servidor de desarrollo: ticket de un solo uso y un Clawdin de mentira por WebSocket', async (t) => {
  if (typeof globalThis.WebSocket !== 'function') {
    t.skip('este Node no trae WebSocket (hace falta Node 22 o más nuevo)');
    return;
  }
  const voice = createDevVoice({ authorized: (req) => req.headers.authorization === 'Bearer tok', replyDelayMs: 5, sentenceMs: 5 });
  const server = createServer((req, res) => {
    const send = (r, status, body) => {
      r.writeHead(status, { 'Content-Type': 'application/json' });
      r.end(JSON.stringify(body));
    };
    if (req.url === '/api/voice/ticket') voice.handleTicket(req, res, send);
    else send(res, 404, {});
  });
  server.on('upgrade', (req, socket) => voice.handleUpgrade(req, socket));
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    assert.equal((await fetch(`${base}/api/voice/ticket`, { method: 'POST' })).status, 401);
    const { ticket } = await (await fetch(`${base}/api/voice/ticket`, { method: 'POST', headers: { Authorization: 'Bearer tok' } })).json();
    const ws = new WebSocket(`${base.replace('http', 'ws')}/api/voice/ws?ticket=${ticket}`);
    ws.binaryType = 'arraybuffer';
    const got = [];
    const finished = new Promise((resolve, reject) => {
      ws.onmessage = (event) => {
        const message = JSON.parse(event.data);
        got.push(message);
        if (message.type === 'hello') {
          ws.send(JSON.stringify({ type: 'listen', state: 'start', mode: 'manual' }));
          for (let i = 0; i < 3; i++) ws.send(new Uint8Array(40));
          ws.send(JSON.stringify({ type: 'listen', state: 'stop' }));
        }
        if (message.type === 'tts' && message.state === 'stop') resolve();
      };
      ws.onerror = () => reject(new Error('falló el WebSocket'));
    });
    await new Promise((resolve) => { ws.onopen = resolve; });
    ws.send(JSON.stringify({ type: 'hello', audio_params: { sample_rate: 16000 } }));
    await finished;
    assert.match(got.find((m) => m.type === 'stt').text, /3 tramas/);
    assert.ok(got.some((m) => m.type === 'llm' && m.emotion));
    assert.equal(got.filter((m) => m.state === 'sentence_start').length, 2);
    // Mientras está abierta, no hay otro ticket.
    assert.equal((await fetch(`${base}/api/voice/ticket`, { method: 'POST', headers: { Authorization: 'Bearer tok' } })).status, 409);
    const closed = new Promise((resolve) => { ws.onclose = resolve; });
    ws.close();
    await closed;
    // El ticket ya se usó.
    const again = new WebSocket(`${base.replace('http', 'ws')}/api/voice/ws?ticket=${ticket}`);
    const result = await new Promise((resolve) => {
      again.onopen = () => resolve('abrió');
      again.onerror = () => resolve('rechazado');
    });
    assert.equal(result, 'rechazado');
  } finally {
    server.closeAllConnections?.();
    await new Promise((resolve) => server.close(resolve));
  }
});
