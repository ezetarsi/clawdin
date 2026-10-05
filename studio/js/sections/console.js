// Consola: monitor serie por Web Serial (115200 por defecto), con pausa,
// limpiar y guardar. El monitor vive en el hub, así que la conexión y las
// líneas siguen ahí aunque cambies de sección.

import { attr, downloadFile, html, on, patch } from '../dom.js';
import { timeOfDay, timestampForFile } from '../format.js';
import { describeOpenError, isUserCancel } from '../serial.js';
import { pageHeader } from '../ui.js';

export const BAUD_RATES = [115200, 230400, 460800, 921600];
const MAX_DOM_LINES = 5000;

const prefs = { baudRate: 115200, timestamps: false, follow: true };

const LEVEL_NAMES = { E: 'error', W: 'aviso', I: 'info', D: 'debug', V: 'detalle', S: 'Studio' };

export function renderToolbar({ state, paused, pending, canReconnect, baudRate, supported }) {
  const open = state === 'open';
  const busy = state === 'opening' || state === 'closing';
  return html`<div class="toolbar-group">
      ${open
        ? html`<button type="button" class="btn" data-action="disconnect" data-key="disconnect"${attr('disabled', busy)}>Desconectar</button>`
        : html`<button type="button" class="btn btn-primary" data-action="connect" data-key="connect"${attr('disabled', busy || !supported)}>${state === 'opening' ? 'Conectando…' : 'Conectar'}</button>
          ${canReconnect ? html`<button type="button" class="btn" data-action="reconnect" data-key="reconnect"${attr('disabled', busy || !supported)}>Reconectar</button>` : ''}`}
      <label class="field-inline">Velocidad
        <select data-action="baud" data-key="baud"${attr('disabled', open || busy)}>
          ${BAUD_RATES.map((b) => html`<option value="${b}"${attr('selected', b === baudRate)}>${b}</option>`)}
        </select>
      </label>
    </div>
    <div class="toolbar-group">
      <button type="button" class="btn" data-action="pause" data-key="pause" aria-pressed="${paused ? 'true' : 'false'}">
        ${paused ? `Seguir${pending ? ` (${pending} nuevas)` : ''}` : 'Pausar'}
      </button>
      <button type="button" class="btn" data-action="clear" data-key="clear">Limpiar</button>
      <button type="button" class="btn" data-action="save" data-key="save">Guardar</button>
      <button type="button" class="btn" data-action="reset" data-key="reset"${attr('disabled', !open)} title="Reinicia la placa con la línea RTS">Reiniciar la placa</button>
    </div>
    <div class="toolbar-group">
      <label class="check-inline"><input type="checkbox" data-action="timestamps" data-key="timestamps"${attr('checked', prefs.timestamps)}> Hora</label>
      <label class="check-inline"><input type="checkbox" data-action="follow" data-key="follow"${attr('checked', prefs.follow)}> Seguir el final</label>
    </div>`;
}

export function statusText(monitor) {
  if (monitor.state === 'open') return `Conectado a ${monitor.baudRate} baudios${monitor.paused ? ' · en pausa' : ''}.`;
  if (monitor.state === 'opening') return 'Conectando…';
  if (monitor.state === 'closing') return 'Desconectando…';
  return monitor.error ? `Desconectado. ${monitor.error}` : 'Desconectado.';
}

export function renderConsolePage(support) {
  return html`${pageHeader('Consola', 'Lo que Clawdin escribe por el USB: el arranque, el WiFi, la conexión con el servidor y los errores.')}
  ${support.ok ? '' : html`<div class="notice notice-error" role="alert"><p>${support.message}</p></div>`}
  <section class="card console-card" aria-label="Monitor serie">
    <div class="console-toolbar" role="toolbar" aria-label="Controles de la consola" data-region="toolbar"></div>
    <p class="console-status" data-region="status" role="status"></p>
    <div class="console-output" data-region="output" role="log" aria-live="off" aria-label="Salida de la placa" tabindex="0"></div>
    <form class="console-send" data-region="send" autocomplete="off">
      <label class="console-send-field">Mandar a la placa
        <input type="text" name="line" data-key="send-line" spellcheck="false" autocomplete="off" autocapitalize="off" data-1p-ignore data-lpignore="true" data-form-type="other" placeholder="clawdin-relay-config …">
      </label>
      <button type="submit" class="btn" data-key="send">Mandar</button>
    </form>
  </section>
  <p class="hint">Mandar a la placa sirve para configurar el relay de Claude Code: pegá la línea que te da <code>install_relay.py --device-line</code> (ver docs/relay.md). Tiene claves: no se muestra y la consola la guarda oculta.</p>
  <p class="hint">Si la placa está en el modo descarga (después de usar BOOT), no escribe nada: desenchufala y volvela a enchufar. Para instalar firmware se cierra la consola sola, porque el puerto lo puede usar uno a la vez.</p>`;
}

function lineElement(doc, line) {
  const el = doc.createElement('div');
  el.className = `ln${line.level ? ` ln-${line.level}` : ''}`;
  const ts = doc.createElement('span');
  ts.className = 'ts';
  ts.textContent = `${timeOfDay(line.time)} `;
  el.append(ts);
  if (line.level === 'E' || line.level === 'W' || line.level === 'S') {
    const sr = doc.createElement('span');
    sr.className = 'sr-only';
    sr.textContent = `${LEVEL_NAMES[line.level]}: `;
    el.append(sr);
  }
  el.append(doc.createTextNode(line.text || ' '));
  return el;
}

export function mount(root, ctx) {
  const { hub } = ctx;
  const monitor = hub.monitor;
  const support = hub.support();
  patch(root, renderConsolePage(support));
  const doc = root.ownerDocument;
  const toolbar = root.querySelector('[data-region="toolbar"]');
  const status = root.querySelector('[data-region="status"]');
  const output = root.querySelector('[data-region="output"]');
  const sendForm = root.querySelector('[data-region="send"]');
  output.classList.toggle('show-ts', prefs.timestamps);

  const renderControls = () => {
    patch(toolbar, renderToolbar({
      state: monitor.state,
      paused: monitor.paused,
      pending: monitor.pendingLines.length,
      canReconnect: Boolean(hub.lastPort),
      baudRate: prefs.baudRate,
      supported: support.ok,
    }));
    status.textContent = statusText(monitor);
    for (const el of sendForm.elements) el.disabled = monitor.state !== 'open';
  };

  // Las líneas se agregan de a tandas, una vez por cuadro. Si el navegador no
  // da cuadros (ventana tapada o minimizada), un temporizador hace lo mismo.
  let queue = [];
  let frame = 0;
  let timer = 0;
  const flush = () => {
    cancelAnimationFrame(frame);
    clearTimeout(timer);
    frame = 0;
    timer = 0;
    if (!queue.length) return;
    const nearBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 48;
    const fragment = doc.createDocumentFragment();
    for (const line of queue.splice(-MAX_DOM_LINES)) fragment.append(lineElement(doc, line));
    queue = [];
    output.append(fragment);
    while (output.childElementCount > MAX_DOM_LINES) output.firstElementChild.remove();
    if (prefs.follow && nearBottom) output.scrollTop = output.scrollHeight;
  };
  const enqueue = (lines) => {
    queue.push(...lines);
    if (queue.length > MAX_DOM_LINES * 2) queue.splice(0, queue.length - MAX_DOM_LINES);
    if (!frame) frame = requestAnimationFrame(flush);
    if (!timer) timer = setTimeout(flush, 250);
  };

  // Lo que ya había (si la consola quedó abierta mientras mirabas otra sección).
  enqueue(monitor.lines.slice(-MAX_DOM_LINES));
  flush();
  output.scrollTop = output.scrollHeight;

  const unsubscribe = monitor.subscribe((event) => {
    if (event.type === 'lines') enqueue(event.lines);
    else if (event.type === 'clear') {
      queue = [];
      output.replaceChildren();
    }
    if (event.type !== 'lines') renderControls();
    else if (status.textContent !== statusText(monitor)) status.textContent = statusText(monitor);
  });

  async function open(port, { afterFlash = false } = {}) {
    try {
      await monitor.open(port, { baudRate: prefs.baudRate });
    } catch (err) {
      ctx.toast(afterFlash
        ? 'No pude reabrir el puerto de la instalación: al reiniciarse, la placa puede aparecer como otro puerto. Tocá Conectar y elegilo de nuevo.'
        : describeOpenError(err), { kind: 'error' });
    }
    renderControls();
  }

  const offs = [
    on(root, 'click', '[data-action]', async (event, el) => {
      const action = el.dataset.action;
      if (action === 'connect') {
        let port;
        try {
          port = await hub.requestPort();
        } catch (err) {
          if (!isUserCancel(err)) ctx.toast(`No pude elegir el puerto: ${err?.message || err}`, { kind: 'error' });
          return;
        }
        await open(port);
      } else if (action === 'reconnect' && hub.lastPort) {
        await open(hub.lastPort);
      } else if (action === 'disconnect') {
        await monitor.close();
        renderControls();
      } else if (action === 'pause') {
        if (monitor.paused) monitor.resume();
        else monitor.pause();
        renderControls();
      } else if (action === 'clear') {
        monitor.clear();
      } else if (action === 'save') {
        const text = monitor.toText({ timestamps: true });
        if (!text) {
          ctx.toast('Todavía no hay nada para guardar.');
          return;
        }
        downloadFile(`clawdin-consola-${timestampForFile()}.txt`, text);
      } else if (action === 'reset') {
        try {
          await monitor.resetBoard();
        } catch (err) {
          ctx.toast(`No pude reiniciar la placa: ${err?.message || err}`, { kind: 'error' });
        }
      }
    }),
    on(root, 'submit', '[data-region="send"]', async (event, form) => {
      event.preventDefault();
      const input = form.elements.line;
      try {
        if (await monitor.writeLine(input.value)) input.value = '';
      } catch (err) {
        ctx.toast(`No pude mandarla: ${err?.message || err}`, { kind: 'error' });
      }
    }),
    on(root, 'change', '[data-action]', (event, el) => {
      const action = el.dataset.action;
      if (action === 'baud') prefs.baudRate = Number(el.value) || 115200;
      else if (action === 'timestamps') {
        prefs.timestamps = el.checked;
        output.classList.toggle('show-ts', prefs.timestamps);
      } else if (action === 'follow') {
        prefs.follow = el.checked;
        if (prefs.follow) output.scrollTop = output.scrollHeight;
      }
    }),
  ];

  renderControls();

  // Después de instalar, Firmware manda acá con ?abrir=1 para ver el arranque.
  if (ctx.params.abrir === '1' && hub.lastPort && monitor.state === 'idle' && support.ok) {
    open(hub.lastPort, { afterFlash: true });
  }

  return () => {
    offs.forEach((off) => off());
    unsubscribe();
    cancelAnimationFrame(frame);
    clearTimeout(timer);
  };
}
