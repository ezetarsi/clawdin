// Los tres archivos de un build para subir: la imagen completa
// (clawdin-amoled-1.75-merged-<versión>.bin de la CI, o merged-binary.bin), la
// app para el OTA (clawdin-amoled-1.75_<versión>.bin de la CI, o xiaozhi.bin) y
// version.json. Se pueden elegir sueltos o dentro del .zip que baja GitHub Actions.
//
// Antes de subir se controla que sean lo que dicen ser y que la versión de
// version.json sea la misma que la que trae la app adentro: si no coinciden,
// el aparato quedaría actualizándose en cada arranque (xiaozhi compara la
// versión que publica el server con la que tiene grabada la app). Y que el
// firmware le pregunte por actualizaciones a este servidor: uno compilado con
// otra URL de OTA (la nube de xiaozhi, por ejemplo) le hace caso a ese otro
// servidor para siempre. Son los mismos controles que hace el servidor
// (server/clawdin/studio_api/firmware.py), que tiene la última palabra.

import { CHIP_NAMES, TARGET_CHIP_ID, inspectImage } from './esp-image.js';
import { isValidVersion } from './format.js';
import { listZip, extractZipEntry } from './zip.js';

const IGNORED_BINS = /(^|[/_-])(bootloader|partition[-_]?table|ota[-_]?data[-_]?initial|srmodels|generated[-_]?assets|assets|phy[-_]?init)[^/]*\.bin$/i;

function baseName(name) {
  return String(name ?? '').split(/[\\/]/).pop();
}

/**
 * Decide qué archivo es cada cosa por el nombre. Devuelve
 * {merged, app, versionJson, ignored[]}, con los objetos originales.
 */
export function classifyBuildFiles(files) {
  const slots = { merged: null, app: null, versionJson: null, ignored: [] };
  const apps = [];
  for (const file of files) {
    const full = String(file?.name ?? '');
    const name = baseName(full).toLowerCase();
    if (!name || full.startsWith('__MACOSX/') || name.startsWith('._')) continue;
    if (name === 'version.json' || name.endsWith('-version.json') || name.endsWith('_version.json')) {
      slots.versionJson ??= file;
    } else if (name.endsWith('.bin') && name.includes('merged')) {
      slots.merged ??= file;
    } else if (name.endsWith('.bin') && !IGNORED_BINS.test(name)) {
      apps.push(file);
    } else {
      slots.ignored.push(file);
    }
  }
  // Si hay varias apps, la que se llama xiaozhi.bin gana.
  apps.sort((a, b) => Number(baseName(b.name).toLowerCase() === 'xiaozhi.bin') - Number(baseName(a.name).toLowerCase() === 'xiaozhi.bin'));
  slots.app = apps[0] ?? null;
  slots.ignored.push(...apps.slice(1));
  return slots;
}

export function looksLikeZip(bytes) {
  return bytes.length >= 4 && bytes[0] === 0x50 && bytes[1] === 0x4b && bytes[2] === 0x03 && bytes[3] === 0x04;
}

/**
 * Saca del .zip los archivos que sirven, como objetos {name, bytes}. Si el
 * .zip no los tiene pero trae otro .zip adentro, busca ahí (un nivel).
 */
export async function filesFromZip(zipBytes, depth = 0) {
  const entries = listZip(zipBytes).filter((e) => !e.isDirectory);
  const slots = classifyBuildFiles(entries);
  const out = [];
  for (const key of ['merged', 'app', 'versionJson']) {
    const entry = slots[key];
    if (entry) out.push({ name: baseName(entry.name), bytes: await extractZipEntry(zipBytes, entry) });
  }
  if (!out.length && depth === 0) {
    const inner = entries.find((e) => /\.zip$/i.test(e.name));
    if (inner) return filesFromZip(await extractZipEntry(zipBytes, inner), depth + 1);
  }
  return out;
}

/** Lee version.json; devuelve {data, error}. */
export function parseVersionJson(text) {
  try {
    const data = JSON.parse(String(text).replace(/^﻿/, ''));
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      return { data: null, error: 'version.json tiene que ser un objeto JSON.' };
    }
    return { data, error: null };
  } catch {
    return { data: null, error: 'version.json no es un JSON válido.' };
  }
}

function chipLabel(id) {
  return CHIP_NAMES[id] ?? `un chip desconocido (id ${id})`;
}

/** Posición de `needle` adentro de `haystack` (dos Uint8Array), o -1. */
export function indexOfBytes(haystack, needle, from = 0) {
  if (!needle.length) return from <= haystack.length ? from : -1;
  const first = needle[0];
  const last = haystack.length - needle.length;
  for (let i = haystack.indexOf(first, from); i !== -1 && i <= last; i = haystack.indexOf(first, i + 1)) {
    let j = 1;
    while (j < needle.length && haystack[i + j] === needle[j]) j++;
    if (j === needle.length) return i;
  }
  return -1;
}

/** Cómo queda la URL de OTA (CONFIG_OTA_URL) adentro de la app: el texto y el cero que lo termina. */
export function otaUrlMarker(url) {
  const text = new TextEncoder().encode(String(url));
  const out = new Uint8Array(text.length + 1);
  out.set(text);
  return out;
}

function sameBytes(a, b) {
  return a.length === b.length && a.every((value, i) => value === b[i]);
}

/**
 * Valida un build. Recibe los bytes de cada archivo (los que falten, null) y,
 * si se sabe, la URL de OTA de este servidor, y devuelve
 * {version, changelog, otaUrl, errors[], warnings[], details}.
 */
export function validateBuild({ merged = null, app = null, versionJsonText = null, expectedOtaUrl = null }) {
  const errors = [];
  const warnings = [];
  const details = {};
  let jsonVersion = null;
  let changelog = null;
  let otaUrl = null;

  if (versionJsonText == null) {
    errors.push('Falta version.json.');
  } else {
    const { data, error } = parseVersionJson(versionJsonText);
    if (error) errors.push(error);
    else {
      details.versionJson = data;
      changelog = data.changelog ?? data.notes ?? null;
      if (data.version == null || data.version === '') {
        errors.push('version.json no tiene el campo "version": el servidor no acepta un build sin versión.');
      } else {
        jsonVersion = String(data.version).trim();
        if (!isValidVersion(jsonVersion)) {
          errors.push(`La versión "${jsonVersion}" no sirve para el OTA: tienen que ser de 2 a 4 números separados por puntos, sin ceros adelante (por ejemplo 1.2.0).`);
        }
      }
      const declared = data.ota_url;
      if (declared == null || declared === '') {
        errors.push('version.json no dice a qué servidor le pregunta este firmware por actualizaciones (falta "ota_url"). Compilalo en GitHub Actions con la variable CLAWDIN_OTA_URL.');
      } else if (typeof declared !== 'string') {
        errors.push('version.json: "ota_url" tiene que ser un texto (la URL de OTA con la que se compiló).');
      } else {
        otaUrl = declared.trim();
        if (expectedOtaUrl && otaUrl !== expectedOtaUrl) {
          errors.push(`Este firmware le pregunta por actualizaciones a ${otaUrl} y este servidor es ${expectedOtaUrl}. Si lo instalás, Clawdin deja de hablar con tu servidor: compilalo con CLAWDIN_OTA_URL = ${expectedOtaUrl}.`);
        }
      }
    }
  }

  let appVersion = null;
  if (app == null) {
    errors.push('Falta la app para el OTA (clawdin-amoled-1.75_<versión>.bin o xiaozhi.bin).');
  } else {
    const info = inspectImage(app);
    details.app = info;
    if (!info.isEsp) errors.push('La app no es una imagen de ESP32 (no empieza con 0xE9).');
    else if (!info.app) {
      errors.push(info.partitionTable
        ? 'En el lugar de la app pusiste la imagen completa: la app es clawdin-amoled-1.75_<versión>.bin (o xiaozhi.bin).'
        : 'La app no tiene la descripción de ESP-IDF (esp_app_desc): ¿es el .bin correcto?');
    } else {
      appVersion = info.app.version;
      if (info.chipId !== TARGET_CHIP_ID) errors.push(`La app es para ${chipLabel(info.chipId)}, no para el ESP32-S3.`);
      if (jsonVersion && appVersion !== jsonVersion) {
        errors.push(`La app trae la versión ${appVersion} y version.json dice ${jsonVersion}. Tienen que coincidir: si no, Clawdin se quedaría actualizando en cada arranque.`);
      }
      if (otaUrl && indexOfBytes(app, otaUrlMarker(otaUrl)) < 0) {
        errors.push(`La app no tiene adentro la URL de OTA de version.json (${otaUrl}): no son del mismo build.`);
      }
    }
  }

  if (merged == null) {
    errors.push('Falta la imagen completa (el .bin con "merged" en el nombre).');
  } else {
    const info = inspectImage(merged);
    details.merged = info;
    if (!info.isEsp) errors.push('La imagen completa no es una imagen de ESP32 (no empieza con 0xE9).');
    else if (info.app) errors.push('En el lugar de la imagen completa pusiste la app sola: la completa es el .bin con "merged" en el nombre.');
    else {
      if (info.chipId !== TARGET_CHIP_ID) errors.push(`La imagen completa es para ${chipLabel(info.chipId)}, no para el ESP32-S3.`);
      if (!info.partitionTable) errors.push('No encontré la tabla de particiones en 0x8000 de la imagen completa.');
      if (!info.embeddedApp) errors.push('No encontré la app dentro de la imagen completa.');
      else if (appVersion && info.embeddedApp.version !== appVersion) {
        errors.push(`La imagen completa trae la versión ${info.embeddedApp.version} y la app la ${appVersion}: son de builds distintos.`);
      } else if (appVersion && details.app?.app) {
        const start = info.embeddedApp.offset;
        if (!sameBytes(merged.subarray(start, start + app.length), app)) {
          errors.push('La app que trae la imagen completa no es igual a la app para el OTA, aunque digan la misma versión: subí los dos archivos del mismo build (por ejemplo, de la misma variante de la placa).');
        }
      }
    }
  }

  if (merged && app && sameBytes(merged, app)) {
    errors.push('La imagen completa y la app son el mismo archivo.');
  }

  return { version: jsonVersion || appVersion, changelog, otaUrl, errors, warnings, details };
}
