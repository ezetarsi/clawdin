// Lectura de imágenes de ESP-IDF: alcanza con los encabezados para saber
// para qué chip es un .bin, si es la app sola o la imagen completa, y qué
// versión trae adentro (esp_app_desc_t).

export const CHIP_NAMES = {
  0: 'ESP32',
  2: 'ESP32-S2',
  5: 'ESP32-C3',
  9: 'ESP32-S3',
  12: 'ESP32-C2',
  13: 'ESP32-C6',
  16: 'ESP32-H2',
  18: 'ESP32-P4',
  20: 'ESP32-C61',
  23: 'ESP32-C5',
};

export const TARGET_CHIP_ID = 9; // ESP32-S3 (Waveshare ESP32-S3-Touch-AMOLED-1.75)

const IMAGE_MAGIC = 0xe9;
const APP_DESC_MAGIC = 0xabcd5432;
const APP_DESC_OFFSET = 32; // 24 del encabezado + 8 del primer segmento
const PARTITION_TABLE_OFFSET = 0x8000;
const APP_ALIGN = 0x10000; // las particiones de app van alineadas a 64 KB

function cString(bytes, start, length) {
  const slice = bytes.subarray(start, start + length);
  const end = slice.indexOf(0);
  return new TextDecoder('utf-8').decode(end >= 0 ? slice.subarray(0, end) : slice);
}

export function isEspImage(bytes, offset = 0) {
  return bytes.length > offset + 24 && bytes[offset] === IMAGE_MAGIC;
}

export function chipId(bytes, offset = 0) {
  if (!isEspImage(bytes, offset)) return null;
  return bytes[offset + 12] | (bytes[offset + 13] << 8);
}

/** esp_app_desc_t de la imagen que empieza en `offset`, o null si no es una app. */
export function readAppDescriptor(bytes, offset = 0) {
  if (!isEspImage(bytes, offset) || bytes.length < offset + APP_DESC_OFFSET + 176) return null;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const d = offset + APP_DESC_OFFSET;
  if (view.getUint32(d, true) !== APP_DESC_MAGIC) return null;
  return {
    offset,
    chipId: chipId(bytes, offset),
    version: cString(bytes, d + 16, 32),
    projectName: cString(bytes, d + 48, 32),
    time: cString(bytes, d + 80, 16),
    date: cString(bytes, d + 96, 16),
    idfVersion: cString(bytes, d + 112, 32),
  };
}

/** Busca la primera app dentro de una imagen completa (en límites de 64 KB). */
export function findAppDescriptor(bytes) {
  for (let offset = 0; offset + APP_DESC_OFFSET + 176 <= bytes.length; offset += APP_ALIGN) {
    const desc = readAppDescriptor(bytes, offset);
    if (desc) return desc;
  }
  return null;
}

export function hasPartitionTable(bytes) {
  return bytes.length > PARTITION_TABLE_OFFSET + 1 && bytes[PARTITION_TABLE_OFFSET] === 0xaa && bytes[PARTITION_TABLE_OFFSET + 1] === 0x50;
}

/** Resumen para mostrar y validar. */
export function inspectImage(bytes) {
  const app = readAppDescriptor(bytes, 0);
  return {
    isEsp: isEspImage(bytes),
    chipId: chipId(bytes),
    chipName: CHIP_NAMES[chipId(bytes)] ?? null,
    app,
    partitionTable: hasPartitionTable(bytes),
    embeddedApp: app ? null : findAppDescriptor(bytes),
  };
}

/**
 * Para grabar por USB en 0x0 tiene que ser la imagen completa: bootloader
 * en 0x0 y tabla de particiones en 0x8000. Devuelve un mensaje de error o null.
 */
export function checkFullImage(bytes) {
  if (!isEspImage(bytes)) return 'Ese archivo no es una imagen de ESP32 (no empieza con 0xE9).';
  const id = chipId(bytes);
  if (id !== TARGET_CHIP_ID) {
    return `Ese archivo es para ${CHIP_NAMES[id] ?? `otro chip (id ${id})`}, no para el ESP32-S3 de Clawdin.`;
  }
  if (readAppDescriptor(bytes, 0)) {
    return 'Ese archivo es la app sola (la del OTA). Por USB hace falta la imagen completa (el .bin con "merged" en el nombre).';
  }
  if (!hasPartitionTable(bytes)) {
    return 'No encontré la tabla de particiones en 0x8000: no parece la imagen completa (el .bin con "merged" en el nombre).';
  }
  return null;
}
