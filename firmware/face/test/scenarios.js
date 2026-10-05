// Escenarios de paridad: la misma lista de comandos la ejecutan el mockup (mockup_runner.js)
// y el motor C++ (parity_host.cpp, que lee el archivo de texto que genera serialize()).
//
// Comandos:
//   seed N            semilla de mulberry32 (Math.random en JS, setSeed en C++)
//   style N           0 ojos flotantes, 1 cuerpo naranja
//   clock H M S       hora local para 'reloj' (Date en JS, setLocalTime en C++)
//   base ID T         gesto persistente en el instante T (ms)
//   play ID T         gesto de una sola vez en el instante T
//   playbase ID T     play() con un gesto persistente: corta el de una sola vez en curso
//   move X Y T        dedo/mirada en (X, Y) celdas
//   leave T           el dedo se fue
//   tap X Y T         toque corto en (X, Y)
//   frames A B STEP   un cuadro en A, A+STEP, ... hasta B inclusive
'use strict';

const T0 = 100000;

// Coordenadas de puntero que el mockup reproduce exactas: x / 24 * 24 === x, y que además
// son representables en float (múltiplos de 1/8).
function exact(v) {
  v = Math.round(v * 8) / 8;
  for (let d = 0; d < 16; d++) {
    for (const c of [v + d / 8, v - d / 8]) if (c >= 0 && c <= 24 && c / 24 * 24 === c) return c;
  }
  throw new Error('sin coordenada exacta cerca de ' + v);
}

function circle(cx, cy, r, n) {
  const pts = [];
  for (let k = 0; k < n; k++) {
    const a = 2 * Math.PI * k / n;
    pts.push([exact(cx + r * Math.cos(a)), exact(cy + r * Math.sin(a))]);
  }
  return pts;
}

function buildScenarios(GL) {
  const out = [];
  let idx = 0;
  const seed = () => (Math.imul(++idx, 2654435761) ^ 0x5EED1234) >>> 0;
  const sname = sty => (sty ? 'cuerpo' : 'ojos');

  // 1) Cada gesto en los dos estilos: los de una sola vez de punta a punta (más 1,5 s de vuelta
  //    a la base o a su 'after'), los persistentes durante 13 s.
  for (const sty of [0, 1]) {
    for (const o of GL) {
      const cmds = [['seed', seed()], ['style', sty], ['clock', 10, 8, 30]];
      if (o.dur) {
        const base = sty ? 'pensando' : 'reposo';
        cmds.push(['base', base, T0 - 400], ['frames', T0 - 400, T0 - 16, 16]);
        cmds.push(['play', o.id, T0], ['frames', T0, T0 + Math.round(o.dur * 1000) + 1500, 16]);
      } else {
        cmds.push(['base', o.id, T0], ['frames', T0, T0 + 13000, 20]);
      }
      out.push({ name: `gesto/${o.id}/${sname(sty)}`, gesture: o.id, cmds });
    }
  }

  // 2) Mirada que sigue al dedo: arrastre en círculo, dedo quieto (a los 1,5 s deja de seguir),
  //    otro punto y el dedo que se va. Incluye gestos sin 'look' para ver que no se mueven.
  for (const sty of [0, 1]) {
    for (const id of ['reposo', 'escuchando', 'hablando', 'hambre', 'mic_off', 'reloj', 'foco', 'trabajando']) {
      const cmds = [['seed', seed()], ['style', sty], ['clock', 4, 41, 7], ['base', id, T0], ['frames', T0, T0 + 180, 20]];
      let t = T0 + 200;
      for (const [x, y] of circle(12, 12, 9, 60)) {
        cmds.push(['move', x, y, t], ['frames', t, t + 32, 16]);
        t += 40;
      }
      cmds.push(['frames', t, t + 2000, 16]); t += 2016;
      cmds.push(['move', 3, 20.5, t], ['frames', t, t + 600, 16]); t += 616;
      cmds.push(['move', 23.5, 0.5, t], ['frames', t, t + 300, 16]); t += 316;
      cmds.push(['leave', t], ['frames', t, t + 1000, 16]);
      out.push({ name: `mirada/${id}/${sname(sty)}`, cmds });
    }
  }

  // 3) Toques: ojo izquierdo, ojo derecho, fuera de los ojos, toques encadenados, toques que se
  //    ignoran durante otro gesto y los bordes exactos de la zona de los ojos.
  for (const sty of [0, 1]) {
    const c = [['seed', seed()], ['style', sty], ['base', 'reposo', T0], ['frames', T0, T0 + 280, 16]];
    c.push(['tap', 7.5, 10, T0 + 300], ['frames', T0 + 300, T0 + 990, 16]);        // ay izquierdo
    c.push(['tap', 16, 10, T0 + 1000], ['frames', T0 + 1000, T0 + 2690, 16]);      // ay derecho durante ay
    c.push(['tap', 12, 18, T0 + 2700], ['frames', T0 + 2700, T0 + 2790, 16]);      // toque
    c.push(['tap', 12, 4, T0 + 2800], ['frames', T0 + 2800, T0 + 2890, 16]);       // toque durante toque
    c.push(['tap', 8, 10, T0 + 2900], ['frames', T0 + 2900, T0 + 4790, 16]);       // ay durante toque
    c.push(['play', 'sorprendido', T0 + 4800], ['frames', T0 + 4800, T0 + 4990, 16]);
    c.push(['tap', 12, 18, T0 + 5000], ['frames', T0 + 5000, T0 + 5190, 16]);      // ignorado
    c.push(['tap', 8, 10, T0 + 5200], ['frames', T0 + 5200, T0 + 6990, 16]);       // ignorado
    c.push(['tap', 6.5, 10, T0 + 7000], ['frames', T0 + 7000, T0 + 7590, 16]);     // borde: toque
    c.push(['tap', 17.5, 12.5, T0 + 7600], ['frames', T0 + 7600, T0 + 8090, 16]);  // borde: toque
    c.push(['tap', 9.375, 7.625, T0 + 8100], ['frames', T0 + 8100, T0 + 9500, 16]); // adentro: ay
    out.push({ name: `toques/reposo/${sname(sty)}`, cmds: c });
  }
  {
    const c = [['seed', seed()], ['style', 0], ['base', 'hablando', T0], ['frames', T0, T0 + 500, 16]];
    c.push(['tap', 20, 4, T0 + 510], ['frames', T0 + 510, T0 + 2500, 16]);
    c.push(['tap', 15, 9, T0 + 2510], ['frames', T0 + 2510, T0 + 4500, 16]);
    out.push({ name: 'toques/hablando/ojos', cmds: c });
  }

  // 4) Cambio de estilo en el medio.
  {
    const c = [['seed', seed()], ['style', 0], ['base', 'esperando', T0], ['frames', T0, T0 + 1990, 16]];
    c.push(['style', 1], ['frames', T0 + 2000, T0 + 3990, 16], ['style', 0], ['frames', T0 + 4000, T0 + 5000, 16]);
    out.push({ name: 'estilo/cambio', cmds: c });
  }

  // 5) Gestos de una sola vez que se reemplazan y cadenas con 'after'.
  {
    const c = [['seed', seed()], ['style', 0], ['base', 'reposo', T0], ['frames', T0, T0 + 90, 16]];
    c.push(['play', 'sorprendido', T0 + 100], ['frames', T0 + 100, T0 + 690, 16]);
    c.push(['play', 'mareado', T0 + 700], ['frames', T0 + 700, T0 + 1990, 16]);
    c.push(['play', 'risa', T0 + 2000], ['frames', T0 + 2000, T0 + 6000, 16]);
    out.push({ name: 'cadena/reemplazo', cmds: c });
  }
  {
    const c = [['seed', seed()], ['style', 1], ['base', 'trabajando', T0], ['frames', T0, T0 + 990, 16]];
    c.push(['play', 'aprobado', T0 + 1000], ['frames', T0 + 1000, T0 + 3490, 16]);
    c.push(['play', 'tarea_lista', T0 + 3500], ['frames', T0 + 3500, T0 + 6990, 16]);
    c.push(['play', 'nacimiento', T0 + 7000], ['frames', T0 + 7000, T0 + 12500, 16]);
    out.push({ name: 'cadena/after', cmds: c });
  }

  // 6) Reloj con otras horas, cruzando el minuto (t % 60 < 0,8 mueve la mirada).
  for (const [h, m, s] of [[23, 59, 59], [0, 0, 0], [15, 47, 12]]) {
    const t0 = 119000;
    const c = [['seed', seed()], ['style', h === 15 ? 1 : 0], ['clock', h, m, s], ['base', 'reloj', t0], ['frames', t0, t0 + 3000, 16]];
    out.push({ name: `reloj/${h}:${m}:${s}`, cmds: c });
  }

  // 7) Calendario de parpadeos largo (60 s) y tiempos grandes (más de 2^31 ms).
  {
    const c = [['seed', 12345], ['style', 0], ['base', 'reposo', T0], ['frames', T0, T0 + 60000, 33]];
    out.push({ name: 'parpadeo/60s', cmds: c });
    const big = 3000000000;
    const d = [['seed', 777], ['style', 1], ['base', 'esperando', big], ['frames', big, big + 5000, 16]];
    d.push(['play', 'subir_nivel', big + 5010], ['frames', big + 5010, big + 9000, 16]);
    out.push({ name: 'tiempo/grande', cmds: d });
  }

  // 8) Pasos que caen justo en el borde del parpadeo (13 ms divide a 130 ms) y cuadros con
  //    intervalos irregulares (5 a 45 ms, como un render real con jitter) mientras se mueve el dedo.
  {
    const c = [['seed', 2024], ['style', 0], ['base', 'pensando', T0], ['frames', T0, T0 + 15000, 13]];
    out.push({ name: 'parpadeo/13ms', cmds: c });
    const j = [['seed', 99], ['style', 1], ['base', 'reposo', T0]];
    let t = T0, k = 0;
    const pts = circle(12, 12, 7, 40);
    const rnd = (() => { let s = 7; return () => (s = Math.imul(s, 1103515245) + 12345 >>> 0) / 4294967296; })();
    while (t < T0 + 10000) {
      if (k % 9 === 0) j.push(['move', ...pts[(k / 9) % pts.length], t]);
      j.push(['frames', t, t, 1]);
      t += 5 + Math.floor(rnd() * 41);
      k++;
    }
    j.push(['play', 'risa', t], ['frames', t, t + 3000, 11]);
    out.push({ name: 'jitter/reposo', cmds: j });
  }
  // play() con un gesto persistente en medio de uno de una sola vez: lo corta y no aplica su
  // 'after' (aprobado -> trabajando).
  for (const sty of [0, 1]) {
    const c = [['seed', 4242 + sty], ['style', sty], ['base', 'reposo', T0 - 200], ['frames', T0 - 200, T0 - 20, 20],
      ['play', 'aprobado', T0], ['frames', T0, T0 + 600, 20], ['playbase', 'hablando', T0 + 610],
      ['frames', T0 + 610, T0 + 3500, 20]];
    out.push({ name: `playbase/aprobado/${sname(sty)}`, cmds: c });
  }
  return out;
}

function serialize(scenarios) {
  const lines = [];
  for (const sc of scenarios) {
    lines.push('scenario ' + sc.name);
    for (const c of sc.cmds) lines.push(c.map(String).join(' '));
    lines.push('end');
  }
  return lines.join('\n') + '\n';
}

module.exports = { buildScenarios, serialize, T0 };
