// La sección Hablar de verdad (studio/js/talk.js y el cliente de la API) contra el
// puente de verdad del Studio (POST /api/voice/ticket y el WebSocket /api/voice/ws),
// con el WebSocket de Node. Lo único de mentira es lo que en el navegador es
// hardware o códec: el micrófono, el AudioWorklet, WebCodecs y los parlantes
// (studio/test/talk-fakes.mjs). Del otro lado del puente hay un xiaozhi falso
// (test_studio_voice.py).
//
//   node studio_voice_client.mjs <base_url> <token>
//
// Imprime un JSON con lo que vio; si algo no encaja, tira (código 1).

import assert from 'node:assert/strict';

import { createApi } from '../../studio/js/api.js';
import { createTalkSession, STOP_DELAY_MS } from '../../studio/js/talk.js';
import { FakeAudioContext, FakeAudioDecoder, FakeAudioEncoder, FakeAudioWorkletNode, fakeEnv, tone } from '../../studio/test/talk-fakes.mjs';

const [base, token] = process.argv.slice(2);
assert.ok(base && token, 'uso: node studio_voice_client.mjs <base_url> <token>');
assert.equal(typeof WebSocket, 'function', 'hace falta Node 22 o más nuevo (WebSocket global)');

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function until(check, what, ms = 8000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (check()) return;
    await sleep(10);
  }
  throw new Error(`no pasó: ${what}`);
}

const realClock = { now: () => Date.now(), setTimeout: (fn, ms) => setTimeout(fn, ms), clearTimeout: (id) => clearTimeout(id) };
const env = fakeEnv({ clock: realClock, WebSocket, location: new URL(base) });
const api = createApi({ baseUrl: new URL('/api', base).toString(), getToken: () => token });
const statuses = [];
const session = createTalkSession({
  api,
  env,
  onChange: (state, what) => {
    if (what === 'status') statuses.push(state.status);
  },
});
const { state } = session;
const report = {};

// ---------------------------------------------------------------- conectar
await session.connect();
await until(() => state.status === 'ready' || state.status === 'off', 'el saludo de xiaozhi');
assert.equal(state.status, 'ready', JSON.stringify(state.notice));
assert.deepEqual(state.limits, { max_seconds: 600, idle_seconds: 120 });
report.socket_url = session.socket.url.replace(/ticket=[^&]+/, 'ticket=…');

// ---------------------------------------------------------------- hablar
session.press();
const worklet = FakeAudioWorkletNode.last;
worklet.feed(tone(600, worklet.context.sampleRate));
await sleep(400); // más que un toque: mantener apretado
await session.release();
assert.equal(state.status, 'thinking');
await until(() => state.status === 'speaking', 'que empiece a hablar');
await until(() => FakeAudioDecoder.last.decoded.length === 2, 'los dos audios de la respuesta');
await until(() => FakeAudioContext.instances[1].sources.length === 2, 'que los audios entren en la cola');
FakeAudioContext.instances[1].play(5); // los parlantes terminan de sonar
await until(() => state.status === 'ready', 'que vuelva a listo');
report.encoded = FakeAudioEncoder.last.encoded.length;
report.packets = FakeAudioEncoder.last.encoded.map((_, i) => 40 + (i % 7));
report.decoded = FakeAudioDecoder.last.decoded.map((chunk) => Buffer.from(chunk.data).toString('latin1'));
report.statuses = [...statuses];

// ---------------------------------------------------------------- escribir
session.sendText('¿qué hora es?');
await until(() => state.transcript.length === 4, 'la respuesta escrita');
FakeAudioContext.instances[1].play(5);
await until(() => state.status === 'ready', 'listo otra vez');
report.transcript = state.transcript.map((e) => [e.role, e.text]);
report.stop_delay_ms = STOP_DELAY_MS;

// ---------------------------------------------------------------- terminar
const socket = session.socket;
session.disconnect();
await until(() => socket.readyState === 3, 'que se cierre el WebSocket');
assert.equal(state.status, 'off');
assert.equal(state.notice, null);
report.track_stopped = env.mediaDevices.tracks[0].stopped;

console.log(JSON.stringify(report));
