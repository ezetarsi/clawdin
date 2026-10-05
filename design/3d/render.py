"""Renders PNG sin OpenGL: un rasterizador con z-buffer en numpy, proyección
ortográfica, sombreado plano y contornos (por profundidad, pieza y quiebre de
normales), para que las previsualizaciones salgan iguales en cualquier PC.
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONDO = (247, 244, 238)
TINTA = (40, 34, 30)


def camara(azimut: float, elevacion: float) -> np.ndarray:
    """Matriz 3x3 mundo -> cámara (x derecha, y arriba, z hacia el que mira).

    azimut 0 = mirando desde -y (el frente del dock) hacia +y; positivo gira
    hacia la derecha del objeto. elevación: grados por encima del horizonte.
    """
    az, el = math.radians(azimut), math.radians(elevacion)
    # Dirección desde el objeto hacia la cámara.
    d = np.array([math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)])
    arriba = np.array([0.0, 0.0, 1.0])
    x = np.cross(arriba, d)
    if np.linalg.norm(x) < 1e-6:
        x = np.array([1.0, 0.0, 0.0])
    x /= np.linalg.norm(x)
    y = np.cross(d, x)
    return np.vstack([x, y, d])


def limites(objetos, azimut: float, elevacion: float) -> tuple[np.ndarray, np.ndarray]:
    """La caja (mínimo, máximo) de los objetos en coordenadas de la cámara."""
    todos = np.vstack([v for v, _, _ in objetos]) @ camara(azimut, elevacion).T
    return todos.min(axis=0), todos.max(axis=0)


def render(objetos, azimut: float, elevacion: float, ancho: int = 900, alto: int = 700,
           ss: int = 2, margen: float = 0.08, titulo: str | None = None,
           luz=(-0.45, 0.55, 0.70), rotulos=(), encuadre=None, quiebres: bool = True) -> Image.Image:
    """``objetos``: lista de (vértices Nx3, caras Mx3, color RGB). ``rotulos``:
    (punto xyz, texto) que se escriben sobre la imagen, centrados en el punto.
    ``encuadre``: (mínimo, máximo) de ``limites()`` para que varias imágenes
    salgan con la misma escala y el mismo centro; si no, se ajusta a los objetos.
    ``quiebres``: también una línea en cada quiebre de normal (las aristas). Sin
    ellas quedan la silueta, los saltos de profundidad y los cambios de pieza:
    más parecido a una pieza de un solo color de verdad."""
    rot = camara(azimut, elevacion)
    W, H = ancho * ss, alto * ss
    lo, hi = encuadre if encuadre is not None else limites(objetos, azimut, elevacion)
    util_w, util_h = W * (1 - 2 * margen), H * (1 - 2 * margen) - (40 * ss if titulo else 0)
    escala = min(util_w / (hi[0] - lo[0]), util_h / (hi[1] - lo[1]))
    cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    off_y = (20 * ss if titulo else 0)

    zbuf = np.full((H, W), -np.inf)
    color = np.zeros((H, W, 3))
    normal = np.zeros((H, W, 3))
    pieza = np.full((H, W), -1, np.int32)
    L = np.array(luz, float)
    L /= np.linalg.norm(L)

    for idx, (verts, caras, rgb) in enumerate(objetos):
        vc = verts @ rot.T
        px = (vc[:, 0] - cx) * escala + W / 2
        py = H / 2 - (vc[:, 1] - cy) * escala + off_y
        pz = vc[:, 2]
        tri = caras
        a, b, c = vc[tri[:, 0]], vc[tri[:, 1]], vc[tri[:, 2]]
        n = np.cross(b - a, c - a)
        largo = np.linalg.norm(n, axis=1)
        ok = largo > 1e-12
        n[ok] /= largo[ok, None]
        visible = ok & (n[:, 2] > 1e-6)
        base = np.asarray(rgb, float) / 255
        luz_dif = np.clip(n @ L, 0, 1)
        rebote = np.clip(-n[:, 1], 0, 1) * 0.08          # un poco de luz desde abajo
        tono = 0.42 + 0.58 * luz_dif + rebote
        for t in np.nonzero(visible)[0]:
            i0, i1, i2 = tri[t]
            x0, y0, z0 = px[i0], py[i0], pz[i0]
            x1, y1, z1 = px[i1], py[i1], pz[i1]
            x2, y2, z2 = px[i2], py[i2], pz[i2]
            xmin = max(int(math.floor(min(x0, x1, x2))), 0)
            xmax = min(int(math.ceil(max(x0, x1, x2))), W - 1)
            ymin = max(int(math.floor(min(y0, y1, y2))), 0)
            ymax = min(int(math.ceil(max(y0, y1, y2))), H - 1)
            if xmin > xmax or ymin > ymax:
                continue
            area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if abs(area) < 1e-12:
                continue
            gx, gy = np.meshgrid(np.arange(xmin, xmax + 1) + 0.5, np.arange(ymin, ymax + 1) + 0.5)
            w0 = ((x1 - gx) * (y2 - gy) - (x2 - gx) * (y1 - gy)) / area
            w1 = ((x2 - gx) * (y0 - gy) - (x0 - gx) * (y2 - gy)) / area
            w2 = 1 - w0 - w1
            dentro = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
            if not dentro.any():
                continue
            z = w0 * z0 + w1 * z1 + w2 * z2
            sub = zbuf[ymin:ymax + 1, xmin:xmax + 1]
            gana = dentro & (z > sub)
            if not gana.any():
                continue
            sub[gana] = z[gana]
            color[ymin:ymax + 1, xmin:xmax + 1][gana] = np.clip(base * tono[t], 0, 1)
            normal[ymin:ymax + 1, xmin:xmax + 1][gana] = n[t]
            pieza[ymin:ymax + 1, xmin:xmax + 1][gana] = idx

    fondo = np.array(FONDO, float) / 255
    img = np.where((pieza >= 0)[..., None], color, fondo)

    # Contornos: cambio de pieza, salto de profundidad o quiebre de normal.
    borde = np.zeros((H, W), bool)
    lleno = pieza >= 0
    zfin = np.where(lleno, zbuf, -1e9)
    salto = 2.0  # mm de profundidad entre píxeles vecinos
    for dy, dx in ((0, 1), (1, 0)):
        p2 = np.roll(pieza, (-dy, -dx), axis=(0, 1))
        z2 = np.roll(zfin, (-dy, -dx), axis=(0, 1))
        n2 = np.roll(normal, (-dy, -dx), axis=(0, 1))
        cambio = (pieza != p2) | (np.abs(zfin - z2) > salto)
        if quiebres:
            cambio |= (np.sum(normal * n2, axis=2) < 0.82) & lleno
        borde |= cambio
    borde[:, -1] = borde[-1, :] = False
    grueso = max(1, ss)
    for k in range(1, grueso):
        borde |= np.roll(borde, k, axis=0) | np.roll(borde, k, axis=1)
    img[borde] = np.array(TINTA, float) / 255 * 0.9 + img[borde] * 0.1

    out = Image.fromarray((img * 255).astype(np.uint8)).resize((ancho, alto), Image.LANCZOS)
    dib = ImageDraw.Draw(out)
    if titulo:
        dib.text((18, 14), titulo, fill=TINTA, font=_fuente(20))
    fuente = _fuente(17)
    for punto, texto in rotulos:
        q = np.asarray(punto, float) @ rot.T
        x = ((q[0] - cx) * escala + W / 2) / ss
        y = (H / 2 - (q[1] - cy) * escala + off_y) / ss
        caja = dib.textbbox((x, y), texto, font=fuente, anchor="mm")
        dib.rectangle((caja[0] - 4, caja[1] - 2, caja[2] + 4, caja[3] + 2), fill=FONDO, outline=TINTA)
        dib.text((x, y), texto, fill=TINTA, font=fuente, anchor="mm")
    return out


def _fuente(tam: int):
    for nombre in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(nombre, tam)
        except OSError:
            continue
    return ImageFont.load_default()


def letra(imagen: Image.Image, texto: str, tam: int = 72) -> Image.Image:
    """Escribe ``texto`` grande arriba a la izquierda (la letra de una variante)."""
    ImageDraw.Draw(imagen).text((22, 10), texto, fill=TINTA, font=_fuente(tam))
    return imagen


def lamina(principal: Image.Image, costado: list[Image.Image]) -> Image.Image:
    """``principal`` a la izquierda y las de ``costado`` apiladas a la derecha."""
    w, h = principal.size
    ancho = max(im.size[0] for im in costado)
    out = Image.new("RGB", (w + ancho, max(h, sum(im.size[1] for im in costado))), FONDO)
    out.paste(principal, (0, 0))
    y = 0
    for im in costado:
        out.paste(im, (w, y))
        y += im.size[1]
    return out


def mosaico(imagenes: list[Image.Image], columnas: int = 2) -> Image.Image:
    w, h = imagenes[0].size
    filas = math.ceil(len(imagenes) / columnas)
    out = Image.new("RGB", (w * columnas, h * filas), FONDO)
    for i, im in enumerate(imagenes):
        out.paste(im, ((i % columnas) * w, (i // columnas) * h))
    return out
