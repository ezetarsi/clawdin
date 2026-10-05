// Firmware: instalar por USB desde el navegador (Web Serial + esptool-js).
//
// El estado de la instalación vive en el módulo (no en la vista): si cambiás
// de sección mientras graba, la grabación sigue y al volver se ve cómo va.

import { checkFullImage, findAppDescriptor } from '../esp-image.js';
import { attr, cls, html, on, patch } from '../dom.js';
import { EWT_URL, flashErrorInfo, flashFirmware, FlashError, macFromLog } from '../flasher.js';
import { formatBytes, formatDate, formatPercent, renderChangelog, sortVersionsDesc } from '../format.js';
import { buildHash } from '../router.js';
import { isUserCancel } from '../serial.js';
import { connectFace, errorBox, errorText, faceFrame, loadingBox, pageHeader } from '../ui.js';

export const STEP_LABELS = {
  download: 'Bajar el firmware',
  connect: 'Conectar con la placa',
  erase: 'Borrar el chip',
  write: 'Grabar y verificar',
  reset: 'Reiniciar',
};

const MAX_LOG_LINES = 2000;

/** Estado de la instalación (compartido entre visitas a la sección). */
export const session = {
  flashing: false,
  step: null,
  done: new Set(),
  progress: null,
  error: null,
  result: null,
  mac: null,
  label: null,
  erase: false,
  log: [],
  slowConnect: false,
  listeners: new Set(),
};

function emit() {
  for (const fn of session.listeners) fn();
}

const prefs = { version: null, source: 'server', erase: false, baudrate: 115200, local: null };

export function stepsFor(erase) {
  return ['download', 'connect', ...(erase ? ['erase'] : []), 'write', 'reset'];
}

export function renderSteps(s) {
  if (!s.flashing && !s.result && !s.error) return '';
  const steps = stepsFor(s.erase);
  return html`<ol class="flash-steps">${steps.map((id) => {
    const active = s.step === id || (s.step === 'manifest' && id === 'download');
    const failed = active && s.error;
    const done = s.done.has(id) || (s.result && !s.error);
    const state = failed ? 'error' : done ? 'done' : active ? 'active' : 'pending';
    const sr = { error: ' (falló)', done: ' (listo)', active: ' (en curso)', pending: '' }[state];
    return html`<li class="${cls('flash-step', `is-${state}`)}"${active && !failed ? html` aria-current="step"` : ''}>
      <span class="step-dot" aria-hidden="true"></span>${STEP_LABELS[id]}<span class="sr-only">${sr}</span>
    </li>`;
  })}</ol>`;
}

export function progressInfo(s) {
  const p = s.progress;
  if (s.step === 'manifest') return { text: 'Leyendo el manifiesto de la versión…', value: null };
  if (s.step === 'download') {
    if (p?.step === 'download' && p.total) return { text: `Bajando el firmware… ${formatBytes(p.done)} de ${formatBytes(p.total)}`, value: p.done / p.total };
    return { text: 'Bajando el firmware…', value: null };
  }
  if (s.step === 'connect') return { text: 'Conectando con la placa…', value: null };
  if (s.step === 'erase') return { text: 'Borrando el chip entero (puede tardar un minuto)…', value: null };
  if (s.step === 'write') {
    const fraction = p?.step === 'write' && p.total ? p.done / p.total : 0;
    return { text: `Grabando… ${formatPercent(fraction)}`, value: fraction };
  }
  if (s.step === 'reset') return { text: 'Reiniciando la placa…', value: 1 };
  return { text: '', value: null };
}

export function renderProgress(s) {
  if (s.flashing) {
    const info = progressInfo(s);
    return html`${renderSteps(s)}
      <div class="progress-row">
        ${info.value == null
          ? html`<progress aria-label="Instalación"></progress>`
          : html`<progress max="1" value="${info.value}" aria-label="Instalación"></progress>`}
      </div>
      <p class="progress-text" role="status">${info.text}</p>
      ${s.step === 'connect' && s.slowConnect
        ? html`<p class="notice notice-warn">¿No avanza? Poné la placa en <a href="#modo-descarga" data-action="goto-boot">modo descarga con BOOT</a>: el navegador sigue intentando un rato.</p>`
        : ''}
      <p class="hint">No desenchufes la placa ni cierres esta pestaña hasta que termine.</p>`;
  }
  if (s.error) {
    const info = flashErrorInfo(s.error.code);
    return html`${renderSteps(s)}
      <div class="notice notice-error" role="alert">
        <p><strong>No se pudo instalar.</strong> ${s.error.message}</p>
        ${s.error.detail ? html`<p class="muted small">Detalle: ${s.error.detail}</p>` : ''}
        ${info.boot ? html`<p><a href="#modo-descarga" data-action="goto-boot">Cómo entrar al modo descarga con BOOT</a></p>` : ''}
      </div>`;
  }
  if (s.result) {
    const seconds = Math.max(1, Math.round(s.result.ms / 1000));
    return html`${renderSteps(s)}
      <div class="notice notice-ok" role="status">
        <p><strong>¡Listo!</strong> Grabé ${s.label ?? 'el firmware'} (${formatBytes(s.result.bytes)} en ${seconds} s). Clawdin se está reiniciando.</p>
        ${s.mac ? html`<p>La MAC de esta placa es <code>${s.mac}</code>: es el Device-Id que va en <code>CLAWDIN_DEVICE_ID</code> del servidor.</p>` : ''}
        <p>La instalación por USB borró el WiFi guardado: en la pantalla te va a pedir que lo conectes de nuevo (crea la red <code>Xiaozhi-XXXX</code>).</p>
        <div class="actions">
          <a class="btn" href="${buildHash('/consola', { abrir: '1' })}">Ver cómo arranca en la consola</a>
        </div>
      </div>`;
  }
  return '';
}

export function renderVersionPicker({ status, versions, error, selected }) {
  if (status === 'loading') return loadingBox('Buscando las versiones…');
  if (status === 'error') return errorBox(error, { retry: 'reload', title: 'No pude traer las versiones del servidor' });
  if (!versions.length) {
    return html`<p class="empty">Todavía no hay versiones publicadas en el servidor. Subí una en <a href="#/actualizaciones">Actualizaciones</a>, o instalá un archivo de la compu desde las opciones avanzadas.</p>`;
  }
  const current = versions.find((v) => v.version === selected) ?? versions[0];
  return html`<div class="field">
      <label for="fw-version">Versión</label>
      <select id="fw-version" data-action="select-version" data-key="fw-version">
        ${versions.map((v, i) => html`<option value="${v.version}"${attr('selected', v === current)}>${v.version}${i === 0 ? ' · la más nueva' : ''}${v.is_ota_target ? ' · destino OTA' : ''}${v.board ? ` · ${v.board}` : ''}</option>`)}
      </select>
    </div>
    <div class="version-detail">
      <p class="meta">${[current.date ? formatDate(current.date) : null, current.size != null ? formatBytes(current.size) : null].filter(Boolean).join(' · ')}</p>
      ${renderChangelog(current.changelog)}
      ${current.manifest_url ? '' : html`<p class="notice notice-warn">Esta versión no tiene manifiesto en el servidor: no se puede instalar por USB.</p>`}
    </div>`;
}

export function renderLocalFile(local) {
  if (!local) return html`<p class="hint">Ningún archivo elegido.</p>`;
  if (local.error) return html`<p class="notice notice-error" role="alert"><code>${local.name}</code>: ${local.error}</p>`;
  return html`<p class="notice notice-ok"><code>${local.name}</code> · ${formatBytes(local.bytes.length)}${local.app ? html` · trae la versión <strong>${local.app.version}</strong>` : ''}. Se graba entero desde la dirección 0x0.</p>`;
}

export function renderFirmwarePage(support) {
  return html`${pageHeader('Firmware', 'Instalá el firmware de Clawdin por USB, desde el navegador: sin programas ni drivers.')}
  ${support.ok
    ? html`<p class="notice notice-ok small">Este navegador puede usar el USB (${support.browser.name}).</p>`
    : html`<div class="notice notice-error" role="alert"><p><strong>Desde acá no se puede instalar.</strong> ${support.message}</p></div>`}
  <section class="card" aria-labelledby="fw-paso1">
    <h2 id="fw-paso1"><span class="step-num">1</span> Elegí qué instalar</h2>
    <div data-region="versions"></div>
    <details class="advanced" data-region="advanced">
      <summary>Opciones avanzadas</summary>
      <div class="advanced-body">
        <label class="check-inline"><input type="checkbox" data-action="erase" data-key="erase"> Borrar el chip entero antes de instalar</label>
        <p class="hint">Cualquier instalación por USB ya deja la memoria como recién grabada (WiFi y ajustes incluidos). Esto además borra lo que la imagen no pisa, como la otra partición de la app: sirve si quedó algo trabado.</p>
        <div class="field-inline">
          <label for="fw-baud">Velocidad</label>
          <select id="fw-baud" data-action="baud" data-key="fw-baud">
            ${[115200, 460800, 921600].map((b) => html`<option value="${b}">${b}${b === 115200 ? ' (la más segura)' : ''}</option>`)}
          </select>
        </div>
        <p class="hint">Con el USB propio del ESP32-S3 la velocidad no cambia nada. Con un adaptador USB-serie (CH340, CP2102), 460800 graba más rápido.</p>
        <fieldset class="source">
          <legend>Origen</legend>
          <label class="check-inline"><input type="radio" name="fw-source" value="server" data-action="source" data-key="src-server"> Una versión del servidor</label>
          <label class="check-inline"><input type="radio" name="fw-source" value="local" data-action="source" data-key="src-local"> Un archivo de la compu (la imagen completa: el .bin con "merged" en el nombre)</label>
        </fieldset>
        <div data-region="local" hidden>
          <button type="button" class="btn" data-action="pick-local" data-key="pick-local">Elegir el .bin</button>
          <input type="file" id="fw-local" accept=".bin,application/octet-stream" hidden>
          <div data-region="local-file"></div>
        </div>
      </div>
    </details>
  </section>
  <section class="card" aria-labelledby="fw-paso2">
    <h2 id="fw-paso2"><span class="step-num">2</span> Conectá a Clawdin e instalá</h2>
    <div class="flash-layout">
      <div class="flash-main">
        <ol class="howto">
          <li>Conectá la placa a la compu con un cable USB-C de datos (algunos cables sólo cargan).</li>
          <li>Tocá <strong>Conectar e instalar</strong> y elegí el puerto. Suele llamarse "USB JTAG/serial debug unit" o "USB Serial Device".</li>
          <li>Esperá a que termine: entre uno y tres minutos.</li>
        </ol>
        <p class="notice notice-warn small">Instalar por USB graba la imagen completa: se pierden el WiFi guardado y lo que Clawdin recuerda (tokens, nivel, modo). Para actualizar sin perderlos, usá el OTA desde <a href="#/actualizaciones">Actualizaciones</a>.</p>
        <button type="button" class="btn btn-primary btn-lg" data-action="flash" data-key="flash"${attr('disabled', !support.ok)}>Conectar e instalar</button>
        <div data-region="progress" aria-live="polite"></div>
      </div>
      <div class="flash-face">${faceFrame({ gesture: 'reposo', title: 'Cara de Clawdin durante la instalación' })}</div>
    </div>
    <details class="log-details">
      <summary>Detalle técnico</summary>
      <pre class="flash-log" data-region="log" tabindex="0" aria-label="Detalle técnico de la instalación"></pre>
    </details>
  </section>
  <section class="card" id="modo-descarga" aria-labelledby="fw-boot" tabindex="-1">
    <h2 id="fw-boot">Si no conecta: modo descarga con BOOT</h2>
    <p>Normalmente la placa entra sola al modo de grabación. Si el instalador dice que no responde, hacelo a mano:</p>
    <ol class="howto">
      <li>Desenchufá el cable USB. Si la placa tiene batería, apagala con el botón PWR o sacale la batería, así se apaga de verdad.</li>
      <li>Mantené apretado el botón <strong>BOOT</strong>.</li>
      <li>Con BOOT apretado, enchufá el cable USB.</li>
      <li>Soltá BOOT. La pantalla queda negra: es normal, está esperando el firmware.</li>
      <li>Tocá <strong>Conectar e instalar</strong> de nuevo y elegí el puerto (puede tener otro nombre que antes).</li>
      <li>Cuando termine, si no arranca sola, desenchufala y volvela a enchufar.</li>
    </ol>
    <p class="hint">Si el puerto no aparece en la lista: probá otro cable u otro puerto USB, y cerrá cualquier otro programa que lo esté usando (monitor serie, IDE de Arduino, VS Code).</p>
  </section>
  <section class="card" aria-labelledby="fw-planb">
    <details data-region="ewt-wrap">
      <summary><h2 id="fw-planb" class="summary-title">Plan B: el instalador de ESP Web Tools</h2></summary>
      <p>Si el instalador de arriba falla siempre, probá con ESP Web Tools, el instalador web de Home Assistant/ESPHome. Usa el mismo manifiesto de la versión elegida. Está en inglés: "Connect", después "Install" y, si pregunta, "Erase device" borra el chip entero (el WiFi guardado se pierde igual: la imagen completa lo pisa).</p>
      <div data-region="ewt"><button type="button" class="btn" data-action="load-ewt" data-key="load-ewt"${attr('disabled', !support.ok)}>Cargar ESP Web Tools</button></div>
    </details>
  </section>`;
}

/** Corre la instalación y va actualizando `session`. */
export async function runFlash({ hub, port, manifestUrl = null, images = null, label, erase, baudrate, flash = flashFirmware, esptool = null }) {
  Object.assign(session, {
    flashing: true,
    step: null,
    done: new Set(),
    progress: null,
    error: null,
    result: null,
    mac: null,
    label,
    erase,
    log: [],
    slowConnect: false,
  });
  emit();
  let slowTimer = null;
  try {
    const result = await flash({
      port,
      manifestUrl,
      images,
      eraseFirst: erase,
      baudrate,
      esptool,
      onStep(step) {
        const shown = (s) => (s === 'manifest' ? 'download' : s);
        if (session.step && shown(session.step) !== shown(step)) session.done.add(shown(session.step));
        session.step = step;
        session.progress = null;
        clearTimeout(slowTimer);
        session.slowConnect = false;
        if (step === 'connect') {
          // esptool-js prueba unos 6 s antes de rendirse: el aviso sale antes.
          slowTimer = setTimeout(() => {
            session.slowConnect = true;
            emit();
          }, 4000);
        }
        emit();
      },
      onProgress(progress) {
        session.progress = progress;
        emit();
      },
      onLog(line) {
        session.log.push(line);
        if (session.log.length > MAX_LOG_LINES) session.log.splice(0, session.log.length - MAX_LOG_LINES);
        session.mac ??= macFromLog(line);
        emit();
      },
    });
    session.result = result;
    session.done = new Set(stepsFor(erase));
    hub?.rememberPort?.(port);
    return result;
  } catch (err) {
    const code = err instanceof FlashError ? err.code : 'write_failed';
    const message = err instanceof FlashError ? err.message : `Algo falló: ${err?.message || err}`;
    const detail = err?.cause?.message && err.cause.message !== message ? err.cause.message : null;
    session.error = { code, message, detail };
    return null;
  } finally {
    clearTimeout(slowTimer);
    session.flashing = false;
    emit();
  }
}

export function mount(root, ctx) {
  const { api, hub } = ctx;
  const support = hub.support();
  patch(root, renderFirmwarePage(support));
  const doc = root.ownerDocument;
  const regions = {
    versions: root.querySelector('[data-region="versions"]'),
    progress: root.querySelector('[data-region="progress"]'),
    log: root.querySelector('[data-region="log"]'),
    local: root.querySelector('[data-region="local"]'),
    localFile: root.querySelector('[data-region="local-file"]'),
    ewt: root.querySelector('[data-region="ewt"]'),
  };
  const flashButton = root.querySelector('[data-action="flash"]');
  const localInput = root.querySelector('#fw-local');
  const list = { status: 'loading', versions: [], error: null };
  if (ctx.params.version) prefs.version = ctx.params.version;

  // Controles avanzados con lo que había elegido antes.
  root.querySelector('[data-action="erase"]').checked = prefs.erase;
  root.querySelector('#fw-baud').value = String(prefs.baudrate);
  root.querySelector(`input[name="fw-source"][value="${prefs.source}"]`).checked = true;
  regions.local.hidden = prefs.source !== 'local';
  if (prefs.source === 'local') root.querySelector('[data-region="advanced"]').open = true;

  const face = connectFace(root.querySelector('.flash-face iframe'));
  let lastGesture = null;
  const setFace = (gesture) => {
    if (gesture !== lastGesture) face.setGesture(gesture);
    lastGesture = gesture;
  };

  const selectedVersion = () => list.versions.find((v) => v.version === prefs.version) ?? list.versions[0] ?? null;

  const renderVersions = () => patch(regions.versions, renderVersionPicker({ ...list, selected: selectedVersion()?.version }));
  const renderLocal = () => patch(regions.localFile, renderLocalFile(prefs.local));
  let renderedLog = 0;
  const renderSession = () => {
    if (ctx.signal.aborted) return;
    patch(regions.progress, renderProgress(session));
    if (session.log.length < renderedLog) {
      regions.log.textContent = '';
      renderedLog = 0;
    }
    if (session.log.length > renderedLog) {
      regions.log.append(doc.createTextNode(`${session.log.slice(renderedLog).join('\n')}\n`));
      renderedLog = session.log.length;
      regions.log.scrollTop = regions.log.scrollHeight;
    }
    flashButton.disabled = session.flashing || !support.ok;
    flashButton.textContent = session.flashing ? 'Instalando…' : session.result || session.error ? 'Instalar de nuevo' : 'Conectar e instalar';
    if (session.flashing) setFace(session.step === 'connect' ? 'pensando' : 'actualizando');
    else if (session.error) setFace('triste');
    else if (session.result) setFace('tarea_lista');
    else setFace('reposo');
  };
  session.listeners.add(renderSession);

  const onBeforeUnload = (event) => {
    if (!session.flashing) return;
    event.preventDefault();
    event.returnValue = '';
  };
  window.addEventListener('beforeunload', onBeforeUnload);

  async function loadVersions() {
    list.status = 'loading';
    renderVersions();
    try {
      list.versions = sortVersionsDesc(await api.listFirmwareVersions());
      list.status = 'ready';
    } catch (err) {
      list.status = 'error';
      list.error = err;
    }
    if (!ctx.signal.aborted) renderVersions();
  }

  async function pickLocal(file) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    const error = checkFullImage(bytes);
    prefs.local = { name: file.name, bytes, error, app: error ? null : findAppDescriptor(bytes) };
    renderLocal();
  }

  async function startFlash() {
    if (session.flashing) return;
    let manifestUrl = null;
    let images = null;
    let label;
    if (prefs.source === 'local') {
      if (!prefs.local || prefs.local.error) {
        ctx.toast('Elegí primero una imagen completa válida en las opciones avanzadas.', { kind: 'error' });
        return;
      }
      images = [{ name: prefs.local.name, data: prefs.local.bytes, address: 0 }];
      label = prefs.local.app ? `la versión ${prefs.local.app.version} (${prefs.local.name})` : prefs.local.name;
    } else {
      const version = selectedVersion();
      if (!version?.manifest_url) {
        ctx.toast(version ? 'Esa versión no tiene manifiesto en el servidor.' : 'No hay ninguna versión para instalar.', { kind: 'error' });
        return;
      }
      manifestUrl = version.manifest_url;
      label = `la versión ${version.version}`;
    }
    // El selector de puertos tiene que abrirse enseguida del clic.
    let port;
    try {
      port = await hub.requestPort();
    } catch (err) {
      if (!isUserCancel(err)) ctx.toast(`No pude elegir el puerto: ${err?.message || err}`, { kind: 'error' });
      return;
    }
    if (hub.monitor.port === port) {
      await hub.releasePort();
      ctx.toast('Cerré la consola para poder usar el puerto.');
    }
    const result = await runFlash({ hub, port, manifestUrl, images, label, erase: prefs.erase, baudrate: prefs.baudrate });
    if (result) ctx.toast('¡Firmware instalado!', { kind: 'ok' });
    else if (flashErrorInfo(session.error?.code).boot) {
      root.querySelector('#modo-descarga')?.classList.add('is-highlighted');
    }
  }

  async function loadEwt() {
    const version = selectedVersion();
    if (!version?.manifest_url) {
      ctx.toast('Elegí una versión del servidor que tenga manifiesto.', { kind: 'error' });
      return;
    }
    patch(regions.ewt, loadingBox('Cargando ESP Web Tools…'));
    try {
      await import(EWT_URL);
    } catch (err) {
      patch(regions.ewt, html`<p class="notice notice-error" role="alert">No pude cargar ESP Web Tools desde el CDN. ${errorText(err)}</p>`);
      return;
    }
    patch(regions.ewt, html`<p>Versión ${version.version}:</p>
      <esp-web-install-button manifest="${version.manifest_url}">
        <button slot="activate" type="button" class="btn btn-primary">Instalar con ESP Web Tools</button>
        <span slot="unsupported">${support.message || 'Este navegador no puede usar el puerto USB.'}</span>
        <span slot="not-allowed">Hace falta entrar al Studio con https.</span>
      </esp-web-install-button>`);
  }

  const offs = [
    on(root, 'click', '[data-action]', async (event, el) => {
      const action = el.dataset.action;
      if (action === 'flash') await startFlash();
      else if (action === 'reload') await loadVersions();
      else if (action === 'pick-local') localInput.click();
      else if (action === 'load-ewt') await loadEwt();
      else if (action === 'goto-boot') {
        event.preventDefault();
        const target = root.querySelector('#modo-descarga');
        target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        target?.focus({ preventScroll: true });
      }
    }),
    // ESP Web Tools abre el puerto por su cuenta: si la consola lo tiene, se cierra antes.
    on(root, 'click', 'esp-web-install-button', () => {
      hub.releasePort();
    }, true),
    on(root, 'change', '[data-action]', (event, el) => {
      const action = el.dataset.action;
      if (action === 'select-version') {
        prefs.version = el.value;
        renderVersions();
      } else if (action === 'erase') prefs.erase = el.checked;
      else if (action === 'baud') prefs.baudrate = Number(el.value) || 115200;
      else if (action === 'source') {
        prefs.source = el.value;
        regions.local.hidden = prefs.source !== 'local';
      }
    }),
    on(root, 'change', '#fw-local', () => {
      const file = localInput.files?.[0];
      if (file) pickLocal(file).finally(() => {
        localInput.value = '';
      });
    }),
  ];

  renderVersions();
  renderLocal();
  renderSession();
  loadVersions();

  return () => {
    offs.forEach((off) => off());
    session.listeners.delete(renderSession);
    window.removeEventListener('beforeunload', onBeforeUnload);
    face.destroy();
  };
}
