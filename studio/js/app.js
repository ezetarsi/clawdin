// La aplicación: pantalla de entrada (token), barra, menú y secciones.

import { isPlausibleToken, normalizeToken } from './auth.js';
import { html, on, patch } from './dom.js';
import { clawdLogo, icon } from './pixel.js';
import { findRoute, parseHash, ROUTES } from './router.js';
import * as consoleSection from './sections/console.js';
import * as firmwareSection from './sections/firmware.js';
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
  personalidad: mountSoon('personalidad'),
  dispositivo: mountSoon('dispositivo'),
  wifi: mountSoon('wifi'),
};

const THEME_KEY = 'clawdin-studio-theme';

export function renderLogin({ message = '' } = {}) {
  return html`<main class="login" id="contenido" tabindex="-1">
    <div class="card login-card">
      <div class="login-logo">${clawdLogo({ size: 56 })}</div>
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

export function renderShell(theme) {
  const light = theme === 'light';
  return html`<header class="topbar">
      <a class="brand" href="#/">${clawdLogo({ size: 24 })}<span>Clawdin <strong>Studio</strong></span></a>
      <div class="topbar-actions">
        <span class="server-pill" data-region="server-pill"></span>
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
  const toast = (message, options) => toaster.show(message, options);
  let current = null;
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
    input.focus();

    api.health().then(
      () => patch(healthEl, html`${badge('En línea', 'ok')} El servidor responde.`),
      (err) => patch(healthEl, html`${badge('Sin conexión', 'error')} ${errorText(err)}`),
    );

    let sending = false;
    cleanupShell.push(
      on(root, 'click', '[data-action="toggle-token"]', (event, el) => {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        el.setAttribute('aria-pressed', String(show));
        el.textContent = show ? 'Ocultar' : 'Mostrar';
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
          return;
        }
        sending = true;
        const submit = form.querySelector('[type="submit"]');
        submit.disabled = true;
        submit.textContent = 'Entrando…';
        try {
          if (await api.verifyToken(token)) {
            tokenStore.set(token);
            showShell();
            return;
          }
          errorEl.textContent = 'Ese token no es válido.';
          input.setAttribute('aria-invalid', 'true');
          input.select();
        } catch (err) {
          errorEl.textContent = errorText(err);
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
      () => patch(pill, badge('Servidor en línea', 'ok')),
      () => patch(pill, badge('Servidor sin conexión', 'error')),
    );
  }

  function showShell() {
    teardownShell();
    let theme = readTheme();
    patch(root, renderShell(theme));
    firstRoute = true;
    cleanupShell.push(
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
