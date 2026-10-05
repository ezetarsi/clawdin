// Voz: escuchar las muestras de cada preset y elegir la activa.

import { messageFromBody } from '../api.js';
import { attr, cls, html, on, patch, safeUrl } from '../dom.js';
import { icon } from '../pixel.js';
import { badge, errorBox, errorText, loadingBox, pageHeader } from '../ui.js';

export const DEFAULT_VOICE = 'timido_tomas';

/**
 * ¿La voz activa es la de fábrica (nadie la eligió desde el Studio)? El
 * servidor lo dice con voice_preset_source ("studio", "env" o "default"); si
 * no lo manda, se mira si hay voice_preset.
 */
export function isDefaultVoice(settings) {
  if (!settings?.voice_preset) return true;
  const source = settings.voice_preset_source;
  return typeof source === 'string' ? source !== 'studio' : false;
}

export function domId(prefix, value) {
  return `${prefix}-${String(value).toLowerCase().replace(/[^a-z0-9_-]+/g, '-')}`;
}

export function createVoiceController(api) {
  const state = {
    status: 'loading', // loading | ready | error
    voices: [],
    settings: {},
    active: null,
    isDefault: false,
    saving: null,
    playing: null,
    error: null,
  };

  return {
    state,

    async load() {
      state.status = 'loading';
      state.error = null;
      try {
        const [voices, settings] = await Promise.all([api.listVoices(), api.getSettings()]);
        state.voices = voices;
        state.settings = settings;
        state.active = settings.voice_preset || DEFAULT_VOICE;
        state.isDefault = isDefaultVoice(settings);
        state.status = 'ready';
      } catch (err) {
        state.status = 'error';
        state.error = err;
      }
    },

    /**
     * Guarda la voz. Manda la configuración completa (la última que dio el
     * servidor) con voice_preset cambiado, así un PUT que reemplaza no borra
     * otros ajustes. Si falla, vuelve a la anterior.
     */
    async choose(id) {
      if (state.saving || id === state.active) return { changed: false };
      const previous = { active: state.active, isDefault: state.isDefault };
      state.saving = id;
      state.active = id;
      state.isDefault = false;
      try {
        const next = { ...state.settings, voice_preset: id };
        const response = await api.saveSettings(next);
        const echoed = response && typeof response === 'object' && !Array.isArray(response) && typeof response.voice_preset === 'string';
        state.settings = echoed ? response : next;
        state.active = state.settings.voice_preset;
        state.isDefault = echoed ? isDefaultVoice(response) : false;
        return { changed: true, message: echoed ? null : messageFromBody(response) };
      } catch (err) {
        state.active = previous.active;
        state.isDefault = previous.isDefault;
        throw err;
      } finally {
        state.saving = null;
      }
    },
  };
}

export function renderVoiceCard(voice, state) {
  const active = voice.id === state.active;
  const playing = voice.id === state.playing;
  const saving = voice.id === state.saving;
  const headingId = domId('voz', voice.id);
  const sample = safeUrl(voice.sample_url);
  return html`<li class="${cls('card', 'voice-card', { 'is-active': active })}">
    <div class="voice-head">
      <h3 id="${headingId}">${voice.label}</h3>
      ${active ? badge(state.isDefault ? 'Activa (por defecto)' : 'Activa', 'accent') : ''}
    </div>
    ${voice.description ? html`<p class="voice-desc">${voice.description}</p>` : ''}
    <p class="voice-id"><code>${voice.id}</code></p>
    <div class="actions">
      <button type="button" class="btn" data-action="play" data-id="${voice.id}" data-key="${domId('play', voice.id)}"
        aria-pressed="${playing ? 'true' : 'false'}" aria-describedby="${headingId}"${attr('disabled', !sample)}>
        ${icon(playing ? 'stop' : 'play')}<span>${playing ? 'Parar' : sample ? 'Escuchar' : 'Sin muestra'}</span>
      </button>
      <button type="button" class="btn ${active ? 'btn-ghost' : 'btn-primary'}" data-action="choose" data-id="${voice.id}"
        data-key="${domId('choose', voice.id)}" aria-describedby="${headingId}" aria-disabled="${active || state.saving ? 'true' : 'false'}">
        ${active ? html`${icon('check')}<span>Elegida</span>` : saving ? 'Guardando…' : 'Elegir esta'}
      </button>
    </div>
  </li>`;
}

export function renderVoices(state) {
  if (state.status === 'loading') return loadingBox('Buscando las voces…');
  if (state.status === 'error') return errorBox(state.error, { retry: 'reload', title: 'No pude traer las voces' });
  if (!state.voices.length) return html`<p class="empty">El servidor no tiene voces para elegir.</p>`;
  const known = state.voices.some((v) => v.id === state.active);
  return html`${!known && state.active
    ? html`<p class="notice notice-warn">La voz guardada en el servidor (<code>${state.active}</code>) no está en esta lista.</p>`
    : ''}
  <ul class="voice-grid">${state.voices.map((v) => renderVoiceCard(v, state))}</ul>`;
}

export function renderVoicePage() {
  return html`${pageHeader('Voz', 'Escuchá cómo suena cada voz de robotito y elegí la que va a usar Clawdin. Todas son en castellano, con el efecto de Wall-E encima.')}
  <div data-region="voices"></div>
  <p class="hint">La voz nueva se usa en las próximas respuestas de Clawdin. Las muestras dicen la misma frase con cada voz.</p>`;
}

export function mount(root, ctx) {
  const controller = createVoiceController(ctx.api);
  const { state } = controller;
  patch(root, renderVoicePage());
  const region = root.querySelector('[data-region="voices"]');
  const render = () => {
    if (!ctx.signal.aborted) patch(region, renderVoices(state));
  };

  const audio = new Audio();
  audio.preload = 'none';
  const stop = () => {
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    state.playing = null;
    render();
  };
  audio.addEventListener('ended', () => {
    state.playing = null;
    render();
  });
  audio.addEventListener('error', () => {
    if (!state.playing) return;
    const voice = state.voices.find((v) => v.id === state.playing);
    state.playing = null;
    render();
    ctx.toast(`No pude reproducir la muestra de ${voice?.label ?? 'esa voz'}.`, { kind: 'error' });
  });

  const offClick = on(root, 'click', '[data-action]', async (event, el) => {
    const action = el.dataset.action;
    const id = el.dataset.id;
    if (action === 'reload') {
      render();
      await controller.load();
      render();
    } else if (action === 'play') {
      if (state.playing === id) {
        stop();
        return;
      }
      const voice = state.voices.find((v) => v.id === id);
      const url = safeUrl(voice?.sample_url);
      if (!url) return;
      audio.pause();
      audio.src = url;
      state.playing = id;
      render();
      try {
        await audio.play();
      } catch (err) {
        if (err?.name !== 'AbortError') {
          state.playing = null;
          render();
          ctx.toast(`No pude reproducir la muestra: ${err?.message || err}`, { kind: 'error' });
        }
      }
    } else if (action === 'choose') {
      if (el.getAttribute('aria-disabled') === 'true') return;
      const voice = state.voices.find((v) => v.id === id);
      const promise = controller.choose(id);
      render();
      try {
        const result = await promise;
        if (result.changed) ctx.toast(result.message || `Listo: Clawdin va a hablar con la voz ${voice?.label ?? id}.`, { kind: 'ok' });
      } catch (err) {
        ctx.toast(`No pude guardar la voz. ${errorText(err)}`, { kind: 'error' });
      }
      render();
    }
  });

  render();
  controller.load().then(render);

  return () => {
    offClick();
    audio.pause();
    audio.removeAttribute('src');
  };
}
