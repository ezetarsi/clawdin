// Actualizaciones: versiones publicadas, el destino del OTA y la subida de
// un build nuevo (el .zip de GitHub Actions o los tres archivos sueltos).

import { classifyBuildFiles, filesFromZip, looksLikeZip, validateBuild } from '../build-files.js';
import { attr, cls, html, on, patch, safeUrl } from '../dom.js';
import { compareVersions, formatBytes, formatDate, formatPercent, renderChangelog, shortHash, sortVersionsDesc } from '../format.js';
import { buildHash } from '../router.js';
import { badge, confirmDialog, errorBox, errorText, loadingBox, pageHeader } from '../ui.js';

export const SLOTS = [
  { key: 'merged', label: 'Imagen completa', hint: 'el .bin con "merged" en el nombre, para instalar por USB' },
  { key: 'app', label: 'App para el OTA', hint: 'clawdin-amoled-1.75_<versión>.bin (o xiaozhi.bin), la que baja Clawdin por WiFi' },
  { key: 'versionJson', label: 'Datos de la versión', hint: 'version.json' },
];

export function createUpdatesController(api) {
  const state = {
    status: 'loading',
    versions: [],
    error: null,
    busy: null, // versión que se está marcando como destino
    // La URL de OTA de este servidor (la que tiene que traer el firmware), si la API la dice.
    expectedOtaUrl: null,
    upload: emptyUpload(),
  };

  function emptyUpload() {
    return {
      files: { merged: null, app: null, versionJson: null },
      ignored: [],
      reading: false,
      readError: null,
      check: null,
      uploading: false,
      progress: 0,
      error: null,
      done: null,
    };
  }

  const controller = {
    state,

    async load() {
      state.status = 'loading';
      state.error = null;
      const versions = api.listFirmwareVersions();
      // Si no la dice (una API vieja), igual controla el servidor al subir.
      const target = state.expectedOtaUrl || !api.getOtaTarget ? null : api.getOtaTarget().catch(() => null);
      try {
        state.versions = sortVersionsDesc(await versions);
        state.status = 'ready';
      } catch (err) {
        state.status = 'error';
        state.error = err;
      }
      const expected = (await target)?.expected_ota_url;
      if (expected) state.expectedOtaUrl = expected;
      controller.revalidate();
    },

    target() {
      return state.versions.find((v) => v.is_ota_target) ?? null;
    },

    async setTarget(version) {
      const item = state.versions.find((v) => v.version === version);
      state.busy = version;
      try {
        await api.setOtaTarget(version, { board: item?.board ?? undefined });
      } finally {
        state.busy = null;
      }
      await controller.load();
    },

    /** Agrega archivos ({name, bytes}) a los casilleros que correspondan. */
    addFiles(items) {
      const slots = classifyBuildFiles(items);
      for (const slot of SLOTS) if (slots[slot.key]) state.upload.files[slot.key] = slots[slot.key];
      state.upload.ignored = slots.ignored.map((f) => f.name);
      state.upload.done = null;
      state.upload.error = null;
      controller.revalidate();
    },

    removeFile(key) {
      state.upload.files[key] = null;
      controller.revalidate();
    },

    revalidate() {
      const { files } = state.upload;
      if (!files.merged && !files.app && !files.versionJson) {
        state.upload.check = null;
        return;
      }
      const check = validateBuild({
        merged: files.merged?.bytes ?? null,
        app: files.app?.bytes ?? null,
        versionJsonText: files.versionJson ? new TextDecoder().decode(files.versionJson.bytes) : null,
        expectedOtaUrl: state.expectedOtaUrl,
      });
      state.upload.check = compareWithPublished(check, state.versions);
    },

    canUpload() {
      const { files, check, uploading } = state.upload;
      return Boolean(files.merged && files.app && files.versionJson && check && !check.errors.length && !uploading);
    },

    async upload({ onProgress } = {}) {
      if (!controller.canUpload()) return null;
      const { files } = state.upload;
      const blob = (f, type) => new File([f.bytes], f.name, { type });
      state.upload.uploading = true;
      state.upload.progress = 0;
      state.upload.error = null;
      try {
        const result = await api.uploadFirmware(
          {
            merged: blob(files.merged, 'application/octet-stream'),
            app: blob(files.app, 'application/octet-stream'),
            versionJson: blob(files.versionJson, 'application/json'),
          },
          {
            onProgress: (fraction) => {
              state.upload.progress = fraction;
              onProgress?.(fraction);
            },
          },
        );
        const version = (result && typeof result === 'object' && typeof result.version === 'string' && result.version) || state.upload.check.version;
        state.upload = emptyUpload();
        state.upload.done = { version };
        await controller.load();
        return version;
      } catch (err) {
        state.upload.error = err;
        throw err;
      } finally {
        state.upload.uploading = false;
      }
    },
  };
  return controller;
}

/** Suma errores y avisos comparando con lo que ya está publicado. */
export function compareWithPublished(check, versions) {
  const out = { ...check, errors: [...check.errors], warnings: [...check.warnings] };
  if (!check.version) return out;
  if (versions.some((v) => v.version === check.version)) {
    out.errors.push(`La versión ${check.version} ya está publicada y el servidor no la va a aceptar: las versiones no se pisan. Compilá una con un número más alto.`);
  }
  const target = versions.find((v) => v.is_ota_target);
  if (target && compareVersions(check.version, target.version) <= 0) {
    out.warnings.push(`No es más nueva que el destino OTA actual (${target.version}): los aparatos que ya la tengan no la van a bajar.`);
  }
  return out;
}

// ---------------------------------------------------------------- vistas

export function renderVersionCard(v, { latest, busy, expectedOtaUrl = null }) {
  const target = v.is_ota_target;
  const ota = safeUrl(v.ota_url);
  const meta = [v.date ? formatDate(v.date) : null, v.size != null ? formatBytes(v.size) : null].filter(Boolean).join(' · ');
  const otherServer = Boolean(v.ota_check_url && expectedOtaUrl && v.ota_check_url !== expectedOtaUrl);
  return html`<li class="${cls('card', 'version-card', { 'is-target': target })}">
    <div class="version-head">
      <h3>Versión ${v.version}</h3>
      <div class="badges">
        ${target ? badge('Destino OTA', 'accent') : ''}
        ${latest ? badge('La más nueva', 'ok') : ''}
        ${v.board ? badge(v.board, 'muted') : ''}
        ${v.variant && v.variant !== v.board ? badge(`variante ${v.variant}`, 'muted') : ''}
      </div>
    </div>
    ${meta ? html`<p class="meta">${meta}</p>` : ''}
    ${renderChangelog(v.changelog)}
    ${v.ota_check_url ? html`<p class="meta">Le pregunta por actualizaciones a <code>${v.ota_check_url}</code></p>` : ''}
    ${otherServer ? html`<p class="notice notice-warn">Este firmware no le pregunta a este servidor (${expectedOtaUrl}): no lo instales ni lo uses para el OTA.</p>` : ''}
    ${v.sha256 ? html`<p class="meta">SHA-256 <code title="${v.sha256}">${shortHash(v.sha256, 16)}</code></p>` : ''}
    <div class="actions">
      <button type="button" class="btn ${target ? 'btn-ghost' : 'btn-primary'}" data-action="ota" data-version="${v.version}"
        data-key="ota-${v.version}" aria-disabled="${target || busy ? 'true' : 'false'}">
        ${target ? 'Es el destino OTA' : busy === v.version ? 'Marcando…' : 'Usar para el OTA'}
      </button>
      <a class="btn" href="${buildHash('/firmware', { version: v.version })}">Instalar por USB</a>
      ${ota ? html`<a class="btn btn-ghost" href="${ota}" download>Bajar la app (.bin)</a>` : ''}
    </div>
  </li>`;
}

export function renderVersions(state) {
  if (state.status === 'loading') return loadingBox('Buscando las versiones…');
  if (state.status === 'error') return errorBox(state.error, { retry: 'reload', title: 'No pude traer las versiones' });
  if (!state.versions.length) {
    return html`<p class="empty">Todavía no hay versiones publicadas. Subí la primera acá abajo.</p>`;
  }
  const target = state.versions.find((v) => v.is_ota_target);
  const latest = state.versions[0];
  return html`<p class="ota-summary">${target
    ? html`Destino OTA: <strong>${target.version}</strong>.${target !== latest ? html` Hay una más nueva (${latest.version}) sin marcar.` : ''}`
    : html`Ninguna versión está marcada para el OTA: Clawdin no se va a actualizar solo hasta que marques una.`}</p>
  <ol class="version-list">${state.versions.map((v) => renderVersionCard(v, { latest: v === latest, busy: state.busy, expectedOtaUrl: state.expectedOtaUrl }))}</ol>`;
}

function describeImage(label, info, size) {
  const parts = [formatBytes(size)];
  if (info?.chipName) parts.push(info.chipName);
  if (info?.partitionTable) parts.push('con tabla de particiones');
  return `${label}: ${parts.join(', ')}.`;
}

export function renderUploadStatus(upload) {
  const { files, check } = upload;
  const slots = html`<ul class="file-slots">${SLOTS.map((slot) => {
    const file = files[slot.key];
    return html`<li class="${cls('file-slot', { 'is-missing': !file })}">
      <span class="slot-label">${slot.label} <small>${slot.hint}</small></span>
      <span class="slot-file">${file
        ? html`<code>${file.name}</code> · ${formatBytes(file.bytes.length)}${file.from ? html` <small>(del ${file.from})</small>` : ''}`
        : html`<span class="muted">Falta</span>`}</span>
      ${file ? html`<button type="button" class="btn btn-ghost btn-small" data-action="remove-file" data-slot="${slot.key}" data-key="remove-${slot.key}" aria-label="Quitar ${slot.label}">Quitar</button>` : ''}
    </li>`;
  })}</ul>`;

  const ignored = upload.ignored.length
    ? html`<p class="hint">No usé: ${upload.ignored.join(', ')}.</p>`
    : '';

  let checks = '';
  if (check) {
    const good = [];
    if (check.version && !check.errors.length) good.push(`Versión ${check.version}.`);
    if (check.otaUrl && !check.errors.length) good.push(`Le pregunta por actualizaciones a ${check.otaUrl}.`);
    const app = check.details.app?.app;
    if (app) good.push(`App: ${app.projectName || 'sin nombre'} ${app.version}, compilada el ${app.date} ${app.time} con ESP-IDF ${app.idfVersion}.`);
    if (check.details.merged?.isEsp && !check.details.merged.app && files.merged) {
      good.push(describeImage('Imagen completa', check.details.merged, files.merged.bytes.length));
    }
    checks = html`<ul class="checks" aria-label="Controles del build">
      ${check.errors.map((t) => html`<li class="check check-error"><span class="check-mark" aria-hidden="true">✕</span><span><span class="sr-only">Error: </span>${t}</span></li>`)}
      ${check.warnings.map((t) => html`<li class="check check-warn"><span class="check-mark" aria-hidden="true">!</span><span><span class="sr-only">Atención: </span>${t}</span></li>`)}
      ${good.map((t) => html`<li class="check check-ok"><span class="check-mark" aria-hidden="true">✓</span><span>${t}</span></li>`)}
    </ul>
    ${check.changelog && !check.errors.length ? html`<div class="changelog-preview"><p class="changelog-title">Notas de la versión</p>${renderChangelog(check.changelog)}</div>` : ''}`;
  }

  return html`${slots}${ignored}${checks}`;
}

export function renderUploadActions(upload, canUpload) {
  const version = upload.check?.version;
  return html`<div class="actions">
      <button type="button" class="btn btn-primary" data-action="upload" data-key="upload"${attr('disabled', !canUpload)}>
        ${upload.uploading ? 'Subiendo…' : version && canUpload ? `Subir la versión ${version}` : 'Subir la versión'}
      </button>
      ${upload.files.merged || upload.files.app || upload.files.versionJson
        ? html`<button type="button" class="btn btn-ghost" data-action="clear-files" data-key="clear-files"${attr('disabled', upload.uploading)}>Empezar de nuevo</button>`
        : ''}
    </div>
    ${upload.uploading ? html`<div class="progress-row">
      <progress max="1" value="${upload.progress}" aria-label="Subida"></progress>
      <span class="progress-text">${formatPercent(upload.progress)}</span>
    </div>` : ''}
    ${upload.error ? html`<p class="notice notice-error" role="alert">No se pudo subir. ${errorText(upload.error)}</p>` : ''}
    ${upload.done ? html`<div class="notice notice-ok" role="status">
      <p>Listo: la versión <strong>${upload.done.version}</strong> quedó publicada. Todavía no es el destino del OTA.</p>
      <button type="button" class="btn btn-primary" data-action="ota" data-version="${upload.done.version}" data-key="ota-done">Usarla para el OTA</button>
    </div>` : ''}`;
}

export function renderUpdatesPage() {
  return html`${pageHeader('Actualizaciones', 'Las versiones del firmware que tiene el servidor. La que marques como destino del OTA es la que Clawdin baja solo por WiFi.')}
  <div class="notice notice-info">
    <p><strong>Cómo funciona.</strong> Cada vez que se prende (y, si está en línea, apenas tocás <em>Usar para el OTA</em>), Clawdin le pregunta al servidor si hay firmware nuevo. Si el destino del OTA es una versión más nueva que la que tiene, la baja por WiFi, la graba y se reinicia solo (la cara muestra el anillo de "Actualizando"). Nunca baja de versión: para volver a una anterior, instalala por USB desde <a href="#/firmware">Firmware</a>.</p>
  </div>
  <section aria-labelledby="versiones-titulo">
    <h2 id="versiones-titulo" class="section-title">Versiones publicadas</h2>
    <div data-region="versions"></div>
  </section>
  <section class="card upload-card" aria-labelledby="subir-titulo">
    <h2 id="subir-titulo">Subir una versión nueva</h2>
    <p>El firmware se compila en GitHub Actions. Bajá el artefacto del build (<code>clawdin-firmware-&lt;variante&gt;-&lt;versión&gt;.zip</code>) o los archivos de la release y soltalos acá. Hacen falta tres: la imagen completa (<code>clawdin-amoled-1.75-merged-&lt;versión&gt;.bin</code>), la app (<code>clawdin-amoled-1.75_&lt;versión&gt;.bin</code>) y <code>version.json</code>; lo demás lo ignoro. Si compilaste a mano, sirven <code>merged-binary.bin</code> y <code>xiaozhi.bin</code>, con un <code>version.json</code> que diga <code>version</code> y <code>ota_url</code>. Antes de subir controlo que sean para el ESP32-S3, que las versiones coincidan y que el firmware le pregunte por actualizaciones a este servidor.</p>
    <div class="dropzone" data-region="drop">
      <p>Soltá el .zip o los archivos acá</p>
      <button type="button" class="btn" data-action="pick-files" data-key="pick-files">Elegir archivos</button>
      <input type="file" id="build-files" multiple accept=".zip,.bin,.json,application/zip,application/json" hidden>
    </div>
    <div data-region="upload-status" aria-live="polite"></div>
    <div data-region="upload-actions"></div>
  </section>`;
}

async function readBrowserFiles(fileList) {
  const items = [];
  for (const file of fileList) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (/\.zip$/i.test(file.name) || looksLikeZip(bytes)) {
      const inner = await filesFromZip(bytes);
      for (const f of inner) items.push({ name: f.name, bytes: f.bytes, from: file.name });
    } else {
      items.push({ name: file.name, bytes, from: null });
    }
  }
  return items;
}

export function mount(root, ctx) {
  const controller = createUpdatesController(ctx.api);
  const { state } = controller;
  patch(root, renderUpdatesPage());
  const regions = {
    versions: root.querySelector('[data-region="versions"]'),
    status: root.querySelector('[data-region="upload-status"]'),
    actions: root.querySelector('[data-region="upload-actions"]'),
    drop: root.querySelector('[data-region="drop"]'),
  };
  const input = root.querySelector('#build-files');

  const renderVersionsRegion = () => !ctx.signal.aborted && patch(regions.versions, renderVersions(state));
  const renderUpload = () => {
    if (ctx.signal.aborted) return;
    patch(regions.status, state.upload.reading ? loadingBox('Leyendo los archivos…') : html`${state.upload.readError
      ? html`<p class="notice notice-error" role="alert">${errorText(state.upload.readError)}</p>` : ''}${renderUploadStatus(state.upload)}`);
    patch(regions.actions, renderUploadActions(state.upload, controller.canUpload()));
  };
  const renderAll = () => {
    renderVersionsRegion();
    renderUpload();
  };

  async function ingest(fileList) {
    if (!fileList?.length || state.upload.uploading) return;
    state.upload.reading = true;
    state.upload.readError = null;
    renderUpload();
    try {
      const items = await readBrowserFiles([...fileList]);
      if (!items.length) throw new Error('No encontré la imagen completa, la app ni version.json en lo que elegiste.');
      controller.addFiles(items);
    } catch (err) {
      state.upload.readError = err;
    } finally {
      state.upload.reading = false;
      renderUpload();
    }
  }

  async function markTarget(version) {
    const current = controller.target();
    const ok = await confirmDialog(root.ownerDocument, {
      title: `¿Usar la ${version} para el OTA?`,
      body: html`<p>Clawdin la va a bajar por WiFi la próxima vez que se prenda, si es más nueva que la que tiene.</p>
        ${current ? html`<p class="muted">Hoy el destino es la ${current.version}.</p>` : ''}`,
      confirmLabel: 'Sí, usarla',
    });
    if (!ok) return;
    const busy = controller.setTarget(version);
    renderVersionsRegion();
    try {
      await busy;
      ctx.toast(`Listo: la ${version} es el destino del OTA.`, { kind: 'ok' });
      if (state.upload.done?.version === version) state.upload.done = null;
    } catch (err) {
      ctx.toast(`No pude marcarla. ${errorText(err)}`, { kind: 'error' });
    }
    renderAll();
    // Si el botón que tenía el foco desapareció (el del aviso de subida), el foco va a la versión.
    const doc = root.ownerDocument;
    if (!root.contains(doc.activeElement)) {
      [...root.querySelectorAll('[data-action="ota"]')].find((b) => b.dataset.version === version)?.focus();
    }
  }

  const offs = [
    on(root, 'click', '[data-action]', async (event, el) => {
      const action = el.dataset.action;
      if (action === 'reload') {
        renderVersionsRegion();
        await controller.load();
        renderAll();
      } else if (action === 'ota') {
        if (el.getAttribute('aria-disabled') === 'true' || state.busy) return;
        await markTarget(el.dataset.version);
      } else if (action === 'pick-files') {
        input.click();
      } else if (action === 'remove-file') {
        controller.removeFile(el.dataset.slot);
        renderUpload();
      } else if (action === 'clear-files') {
        for (const slot of SLOTS) controller.removeFile(slot.key);
        state.upload.ignored = [];
        state.upload.error = null;
        renderUpload();
      } else if (action === 'upload') {
        const pending = controller.upload({ onProgress: () => renderUpload() });
        renderUpload();
        try {
          const version = await pending;
          if (version) ctx.toast(`Versión ${version} subida.`, { kind: 'ok' });
        } catch {
          // el error queda en la vista
        }
        renderAll();
      }
    }),
    on(root, 'change', '#build-files', () => {
      ingest(input.files).finally(() => {
        input.value = '';
      });
    }),
  ];

  const zone = regions.drop;
  const prevent = (event) => {
    event.preventDefault();
    event.stopPropagation();
  };
  const onDragOver = (event) => {
    prevent(event);
    zone.classList.add('is-over');
  };
  const onDragLeave = (event) => {
    prevent(event);
    zone.classList.remove('is-over');
  };
  const onDrop = (event) => {
    prevent(event);
    zone.classList.remove('is-over');
    ingest(event.dataTransfer?.files);
  };
  zone.addEventListener('dragover', onDragOver);
  zone.addEventListener('dragleave', onDragLeave);
  zone.addEventListener('drop', onDrop);

  renderAll();
  controller.load().then(renderAll);

  return () => {
    offs.forEach((off) => off());
    zone.removeEventListener('dragover', onDragOver);
    zone.removeEventListener('dragleave', onDragLeave);
    zone.removeEventListener('drop', onDrop);
  };
}
