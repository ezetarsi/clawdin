// Lector mínimo de .zip (lo que baja GitHub Actions como artefacto), sin
// bibliotecas: índice central, ZIP64 y deflate con DecompressionStream.

export class ZipError extends Error {
  constructor(message) {
    super(message);
    this.name = 'ZipError';
  }
}

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

export function crc32(bytes) {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

async function inflateRaw(data) {
  if (typeof DecompressionStream === 'undefined') {
    throw new ZipError('Este navegador no puede descomprimir el .zip: descomprimilo y elegí los archivos sueltos.');
  }
  const stream = new Blob([data]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** Lista las entradas del .zip (sin descomprimir). */
export function listZip(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let eocd = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 22 - 0xffff); i--) {
    if (view.getUint32(i, true) === 0x06054b50) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) throw new ZipError('No es un .zip válido.');
  let count = view.getUint16(eocd + 10, true);
  let cdOffset = view.getUint32(eocd + 16, true);
  if (count === 0xffff || cdOffset === 0xffffffff) {
    const locator = eocd - 20;
    if (locator >= 0 && view.getUint32(locator, true) === 0x07064b50) {
      const eocd64 = Number(view.getBigUint64(locator + 8, true));
      if (view.getUint32(eocd64, true) === 0x06064b50) {
        count = Number(view.getBigUint64(eocd64 + 32, true));
        cdOffset = Number(view.getBigUint64(eocd64 + 48, true));
      }
    }
  }
  const decoder = new TextDecoder('utf-8');
  const entries = [];
  let p = cdOffset;
  for (let n = 0; n < count; n++) {
    if (p + 46 > bytes.length || view.getUint32(p, true) !== 0x02014b50) {
      throw new ZipError('El índice del .zip está roto.');
    }
    const flags = view.getUint16(p + 8, true);
    const method = view.getUint16(p + 10, true);
    const crc = view.getUint32(p + 16, true);
    let compressedSize = view.getUint32(p + 20, true);
    let size = view.getUint32(p + 24, true);
    const nameLength = view.getUint16(p + 28, true);
    const extraLength = view.getUint16(p + 30, true);
    const commentLength = view.getUint16(p + 32, true);
    let localOffset = view.getUint32(p + 42, true);
    const name = decoder.decode(bytes.subarray(p + 46, p + 46 + nameLength));
    let e = p + 46 + nameLength;
    const extraEnd = e + extraLength;
    while (e + 4 <= extraEnd) {
      const id = view.getUint16(e, true);
      const length = view.getUint16(e + 2, true);
      if (id === 0x0001) {
        let q = e + 4;
        if (size === 0xffffffff) {
          size = Number(view.getBigUint64(q, true));
          q += 8;
        }
        if (compressedSize === 0xffffffff) {
          compressedSize = Number(view.getBigUint64(q, true));
          q += 8;
        }
        if (localOffset === 0xffffffff) localOffset = Number(view.getBigUint64(q, true));
      }
      e += 4 + length;
    }
    entries.push({
      name,
      method,
      crc,
      size,
      compressedSize,
      localOffset,
      encrypted: Boolean(flags & 1),
      isDirectory: name.endsWith('/'),
    });
    p += 46 + nameLength + extraLength + commentLength;
  }
  return entries;
}

/** Descomprime una entrada y controla tamaño y CRC. */
export async function extractZipEntry(bytes, entry) {
  if (entry.encrypted) throw new ZipError(`${entry.name} está encriptado dentro del .zip.`);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const lo = entry.localOffset;
  if (lo + 30 > bytes.length || view.getUint32(lo, true) !== 0x04034b50) {
    throw new ZipError(`No encontré ${entry.name} dentro del .zip.`);
  }
  const start = lo + 30 + view.getUint16(lo + 26, true) + view.getUint16(lo + 28, true);
  const compressed = bytes.subarray(start, start + entry.compressedSize);
  let data;
  if (entry.method === 0) data = compressed.slice();
  else if (entry.method === 8) {
    try {
      data = await inflateRaw(compressed);
    } catch (err) {
      if (err instanceof ZipError) throw err;
      throw new ZipError(`${entry.name} está dañado dentro del .zip.`);
    }
  } else throw new ZipError(`${entry.name} usa una compresión que no conozco (${entry.method}).`);
  if (data.length !== entry.size || crc32(data) !== entry.crc) {
    throw new ZipError(`${entry.name} está dañado dentro del .zip.`);
  }
  return data;
}
