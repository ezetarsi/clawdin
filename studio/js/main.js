// Arranque del Studio en el navegador.

import { createApi } from './api.js';
import { createApp } from './app.js';
import { createTokenStore, safeSessionStorage } from './auth.js';
import { createSerialHub } from './serial.js';

function localStorageOrNull() {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

// La base de la API se puede cambiar en index.html (<meta name="clawdin-api-base">)
// si el Studio se publica detrás de otro prefijo.
const apiBase = document.querySelector('meta[name="clawdin-api-base"]')?.content || '/api';
const tokenStore = createTokenStore(safeSessionStorage(window));
let app = null;
const api = createApi({
  baseUrl: apiBase,
  getToken: () => tokenStore.get(),
  onUnauthorized: () => app?.handleUnauthorized(),
});
const hub = createSerialHub({ nav: navigator });

app = createApp({
  root: document.getElementById('app'),
  api,
  tokenStore,
  hub,
  win: window,
  storage: localStorageOrNull(),
});
app.start();
