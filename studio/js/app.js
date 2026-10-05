// La aplicación: pantalla de entrada (token), barra, menú y secciones.

import { isPlausibleToken, normalizeToken } from './auth.js';
import { html, on, patch } from './dom.js';
import { loginMood, mascotsQuiet, mountMascot, renderMascot, setMascotsQuiet } from './mascot.js';
import { icon } from './pixel.js';
import { findRoute, parseHash, ROUTES } from './router.js';
import * as consoleSection from './sections/console.js';
import * as firmwareSection from './sections/firmware.js';
import * as hablarSection from './sections/hablar.js';
import * as homeSection from './sections/home.js';
import { mountSoon } from './sections/soon.js';
import * as updatesSection from './sections/updates.js';
import * as voiceSection from './sections/voice.js';
import { badge, broadcastFaceTheme, confirmDialog, createToaster, errorText } from './ui.js';

export const SECTIONS = {
  inicio: homeSection.mount,
  firmware: firmwareSection.mount,
  consola: consoleSection.mount,
  actualizaciones: updatesSection.mount,
  voz: voiceSection.mount,
  hablar: hablarSection.mount,
  personalidad: mountSoon('personalidad'),
  dispositivo: mountSoon('dispositivo'),
  wifi: mountSoon('wifi'),
};

const THEME_KEY = 'clawdin-studio-theme';
const QUIET_KEY = 'clawdin-studio-clawdin-quieto';

export function renderLogin({ message = '' } = {}) {
  return html`<main class="login" id="contenido" tabindex="-1">
    <div class="card login-card">
      <div class="login-logo">${renderMascot({ size: 56 })}</div>
      <h1>Clawdin Studio</h1>
      <p class="lead">Pegá el token del Studio para entrar. Es el que pusiste en el <code>.env</code> del servidor.</p>
      ${message ? html`<p class="notice notice-warn" role="alert">${message}</p>` : ''}
      <form data-action="login" novalidate>
        <input type="text" name="username" value="clawdin-studio" autocomplete="username" class="sr-only" tabindex="-1" aria-hidden="true" readonly>
        <label for="token">Token del Studio</label>
        <div class="input-row">
          <input id="token" name="token" type="password" autocomplete="current-password" spellcheck="false"
            autocapitalize="off" required aria-describedby="token-ayuda login-error">
          <button type="button" class="btn btn-ghost" data-action="toggle-token" aria-pressed="false" aria-controls="token">Mostrar</button>
        </div>
        <p id="token-ayuda" class="hint">Queda guardado sólo en esta pestaña y se borra al cerrarla.</p>
        <p id="login-error" class="field-error" aria-live="assertive"></p>
        <button class="btn btn-primary btn-block" type="submit">Entrar</button>
      </form>
      <p class="server-line" data-region="health" aria-live="polite"><span class="muted">Consultando el servidor…</span></p>
    </div>
  </main>`;
}

export function renderNav(activeId) {
  const item = (route) => html`<li><a href="#${route.path}" class="nav-link"${route.id === activeId ? html` aria-current="page"` : ''}>
      ${icon(route.icon)}<span>${route.label}</span>${route.group === 'v2' ? html`<span class="nav-soon">pronto</span>` : ''}
    </a></li>`;
  return html`<ul class="nav-list">${ROUTES.filter((r) => r.group === 'v1').map(item)}</ul>
    <p class="nav-group" id="nav-v2">Próximamente</p>
    <ul class="nav-list" aria-labelledby="nav-v2">${ROUTES.filter((r) => r.group === 'v2').map(item)}</ul>`;
}

export function renderShell(theme, { quiet = false } = {}) {
  const light = theme === 'light';
  return html`<header class="topbar">
      <div class="brand">${renderMascot({ size: 24, className: 'mascot-brand' })}<a class="brand-link" href="#/">Clawdin <strong>Studio</strong></a></div>
      <div class="topbar-actions">
        <span class="server-pill" data-region="server-pill"></span>
        <button type="button" class="btn btn-ghost btn-icon" data-action="mascot-quiet" aria-pressed="${String(quiet)}" aria-label="Dejar quieto a Clawdin" title="Clawdin quieto">${icon('pause')}</button>
        <button type="button" class="btn btn-ghost btn-icon" data-action="theme" aria-label="${light ? 'Usar el tema oscuro' : 'Usar el tema claro'}" title="${light ? 'Tema oscuro' : 'Tema claro'}">${icon(light ? 'moon' : 'sun')}</button>
        <button type="button" class="btn btn-ghost" data-action="logout">Salir</button>
      </div>
    </header>
    <div class="shell">
      <nav class="sidenav" aria-label="Secciones" data-region="nav"></nav>
      <main id="contenido" class="content" tabindex="-1"></main>
    </div>`;
}

export function createApp({ root, api, tokenStore, hub, win = window, storage = null }) {
  const doc = root.ownerDocument;
  const toastRegion = doc.querySelector('[data-region="toasts"]');
  const toaster = createToaster(toastRegion);
  let current = null;
  let brandMascot = null;
  // El Clawdin de la barra acompaña los avisos: contento con los buenos, triste con los errores.
  const toast = (message, options = {}) => {
    const el = toaster.show(message, options);
    if (options.kind === 'error') brandMascot?.setMood('sad');
    else if (options.kind === 'ok') brandMascot?.setMood('happy');
    return el;
  };
  let cleanupShell = [];
  let healthTimer = null;
  let firstRoute = true;

  function readTheme() {
    try {
      return storage?.getItem(THEME_KEY) === 'light' ? 'light' : 'dark';
    } catch {
      return 'dark';
    }
  }

  function readQuiet() {
    try {
      return storage?.getItem(QUIET_KEY) === '1';
    } catch {
      return false;
    }
  }

  function applyTheme(theme) {
    doc.documentElement.dataset.theme = theme;
    doc.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'light' ? '#faf9f5' : '#141413');
  }

  function unmountSection() {
    if (!current) return;
    current.abort.abort();
    try {
      current.cleanup?.();
    } catch (err) {
      console.error(err);
    }
    current = null;
  }

  function teardownShell() {
    unmountSection();
    cleanupShell.forEach((off) => off());
    cleanupShell = [];
    clearInterval(healthTimer);
  }

  function showLogin(message = '') {
    teardownShell();
    doc.title = 'Entrar · Clawdin Studio';
    patch(root, renderLogin({ message }));
    const form = root.querySelector('form[data-action="login"]');
    const input = root.querySelector('#token');
    const errorEl = root.querySelector('#login-error');
    const healthEl = root.querySelector('[data-region="health"]');
    const fieldRow = root.querySelector('.input-row');
    const mascot = mountMascot(root.querySelector('.login-logo [data-mascot]'), { win });
    let offline = false;
    // Clawdin se tapa los ojos mientras escribís el token, espía si lo mostrás
    // y se duerme si el servidor no contesta. `focusTarget` es lo que tiene (o va a tener) el foco.
    const syncMood = (focusTarget) => mascot.setMood(loginMood({
      focused: Boolean(focusTarget && fieldRow.contains(focusTarget)),
      empty: input.value === '',
      visible: input.type === 'text',
      offline,
    }));
    cleanupShell.push(() => mascot.destroy());
    input.focus();
    syncMood(doc.activeElement);

    api.health().then(
      () => {
        offline = false;
        syncMood(doc.activeElement);
        patch(healthEl, html`${badge('En línea', 'ok')} El servidor responde.`);
      },
      (err) => {
        offline = true;
        syncMood(doc.activeElement);
        patch(healthEl, html`${badge('Sin conexión', 'error')} ${errorText(err)}`);
      },
    );

    let sending = false;
    cleanupShell.push(
      on(root, 'focusin', '.input-row', (event) => syncMood(event.target)),
      on(root, 'focusout', '.input-row', (event) => syncMood(event.relatedTarget)),
      on(root, 'input', '#token', () => syncMood(doc.activeElement)),
      on(root, 'click', '[data-action="toggle-token"]', (event, el) => {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        el.setAttribute('aria-pressed', String(show));
        el.textContent = show ? 'Ocultar' : 'Mostrar';
        // Safari no le da el foco al botón con el clic: lo que vale es dónde quedó el foco de verdad.
        syncMood(doc.activeElement);
      }),
      on(root, 'submit', 'form[data-action="login"]', async (event) => {
        event.preventDefault();
        if (sending) return;
        const token = normalizeToken(input.value);
        errorEl.textContent = '';
        input.removeAttribute('aria-invalid');
        if (!isPlausibleToken(token)) {
          errorEl.textContent = token ? 'Ese token parece incompleto: copialo entero, sin espacios.' : 'Pegá el token para entrar.';
          input.setAttribute('aria-invalid', 'true');
          input.focus();
          mascot.setMood('sad');
          return;
        }
        sending = true;
        const submit = form.querySelector('[type="submit"]');
        submit.disabled = true;
        submit.textContent = 'Entrando…';
        try {
          if (await api.verifyToken(token)) {
            tokenStore.set(token);
            // Sin esperar a ninguna animación: festeja el Clawdin de la barra.
            showShell({ celebrate: true });
            return;
          }
          errorEl.textContent = 'Ese token no es válido.';
          input.setAttribute('aria-invalid', 'true');
          input.select();
          mascot.setMood('sad');
        } catch (err) {
          errorEl.textContent = errorText(err);
          mascot.setMood('sad');
        } finally {
          sending = false;
          if (submit.isConnected) {
            submit.disabled = false;
            submit.textContent = 'Entrar';
          }
        }
      }),
    );
  }

  function refreshHealth() {
    const pill = root.querySelector('[data-region="server-pill"]');
    if (!pill) return;
    api.health().then(
      () => {
        patch(pill, badge('Servidor en línea', 'ok'));
        brandMascot?.setMood('idle');
      },
      () => {
        patch(pill, badge('Servidor sin conexión', 'error'));
        brandMascot?.setMood('sleep');
      },
    );
  }

  function showShell({ celebrate = false } = {}) {
    teardownShell();
    let theme = readTheme();
    patch(root, renderShell(theme, { quiet: mascotsQuiet() }));
    firstRoute = true;
    const mascot = mountMascot(root.querySelector('.topbar [data-mascot]'), { win });
    brandMascot = mascot;
    if (celebrate) mascot.setMood('happy');
    cleanupShell.push(
      () => {
        mascot.destroy();
        if (brandMascot === mascot) brandMascot = null;
      },
      on(root, 'click', '[data-action="logout"]', async () => {
        const ok = await confirmDialog(doc, {
          title: '¿Salir del Studio?',
          body: html`<p>Se borra el token de esta pestaña. Para volver a entrar lo vas a tener que pegar de nuevo.</p>`,
          confirmLabel: 'Salir',
        });
        if (!ok) return;
        await hub.releasePort().catch(() => {});
        tokenStore.clear();
        showLogin();
      }),
      // Para quien no quiere nada moviéndose en pantalla (vale para todos los Clawdin y queda guardado).
      on(root, 'click', '[data-action="mascot-quiet"]', (event, el) => {
        const quiet = !mascotsQuiet();
        try {
          storage?.setItem(QUIET_KEY, quiet ? '1' : '0');
        } catch {
          // queda sólo para esta visita
        }
        setMascotsQuiet(quiet);
        el.setAttribute('aria-pressed', String(quiet));
      }),
      on(root, 'click', '[data-action="theme"]', (event, el) => {
        theme = theme === 'light' ? 'dark' : 'light';
        try {
          storage?.setItem(THEME_KEY, theme);
        } catch {
          // el tema queda sólo para esta visita
        }
        applyTheme(theme);
        broadcastFaceTheme(doc, theme);
        const light = theme === 'light';
        el.setAttribute('aria-label', light ? 'Usar el tema oscuro' : 'Usar el tema claro');
        el.title = light ? 'Tema oscuro' : 'Tema claro';
        patch(el, icon(light ? 'moon' : 'sun'));
      }),
    );
    refreshHealth();
    healthTimer = setInterval(refreshHealth, 60_000);
    route();
  }

  function route() {
    if (!tokenStore.get()) {
      showLogin();
      return;
    }
    const hash = win.location.hash;
    if (hash && !hash.startsWith('#/') && current) {
      // Un ancla dentro de la página (#modo-descarga, #contenido): no es una ruta.
      doc.getElementById(decodeURIComponent(hash.slice(1)))?.focus?.();
      return;
    }
    const main = root.querySelector('#contenido.content');
    if (!main) {
      showShell();
      return;
    }
    const { path, params } = parseHash(win.location.hash);
    const found = findRoute(path) ?? ROUTES[0];
    unmountSection();
    const nav = root.querySelector('[data-region="nav"]');
    patch(nav, renderNav(found.id));
    // En pantallas angostas el menú es una tira horizontal: que se vea la sección actual.
    nav.querySelector('[aria-current="page"]')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
    doc.title = found.id === 'inicio' ? 'Clawdin Studio' : `${found.label} · Clawdin Studio`;
    const abort = new AbortController();
    main.replaceChildren();
    main.scrollTop = 0;
    let cleanup = null;
    try {
      cleanup = SECTIONS[found.id](main, { api, hub, toast, params, signal: abort.signal, navigate: (hash) => { win.location.hash = hash; } });
    } catch (err) {
      console.error(err);
      patch(main, html`<div class="notice notice-error" role="alert"><p>Esta sección no pudo arrancar: ${errorText(err)}</p></div>`);
    }
    current = { id: found.id, abort, cleanup };
    if (!firstRoute) {
      const heading = main.querySelector('h1');
      (heading ?? main).focus({ preventScroll: false });
      win.scrollTo?.(0, 0);
    }
    firstRoute = false;
  }

  return {
    start() {
      applyTheme(readTheme());
      setMascotsQuiet(readQuiet());
      win.addEventListener('hashchange', route);
      // El salto al contenido no toca el hash (si no, el router lo tomaría como ruta).
      on(doc.body, 'click', '.skip-link', (event) => {
        event.preventDefault();
        doc.getElementById('contenido')?.focus();
      });
      if (tokenStore.get()) showShell();
      else showLogin();
    },
    /** La API contestó 401: el token venció o cambió. */
    handleUnauthorized() {
      if (!tokenStore.get()) return;
      tokenStore.clear();
      showLogin('El servidor no aceptó el token (¿cambió o venció?). Volvé a entrar.');
    },
    toast,
  };
}
