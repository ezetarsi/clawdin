// Agregado del Studio al mockup de la cara (face.js, generado).
//
// - ?compacto: sólo la pantalla y el nombre del gesto.
// - ?gesto=<id>: arranca con ese gesto; sin él, en modo compacto hace una ronda.
// - Mensajes desde la página que la contiene (postMessage):
//     {type: 'clawdin:gesture', id}   muestra ese gesto y corta la ronda
//     {type: 'clawdin:cycle'}         vuelve a la ronda
//     {type: 'clawdin:theme', theme}  'light' o 'dark' (también ?tema=claro)
//     {type: 'clawdin:still'}         quieta: cada gesto se dibuja un ratito y se
//                                     congela (sin parpadeo); para movimiento reducido
//   y al cargar avisa {type: 'clawdin:ready', gestures: [{id, label, category}]}.
//
// Es un script clásico a propósito: usa GL, GM, play() y nb (el próximo parpadeo) de face.js.
(function () {
  'use strict';
  var params = new URLSearchParams(location.search);
  var compact = params.has('compacto');
  var first = params.get('gesto');
  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var ROUND = ['reposo', 'escuchando', 'pensando', 'hablando', 'contento', 'risa', 'enamorado',
    'trabajando', 'esperando', 'aprobado', 'tarea_lista', 'sorprendido', 'mimos', 'durmiendo'];
  var timer = null;
  var index = 0;

  // Modo quieto: face.js pide cada cuadro con requestAnimationFrame. Pasado el
  // ratito de acomodarse, el pedido queda guardado y no se dibuja más hasta el
  // próximo gesto (o cambio de tema). Un gesto de una vez se deja terminar.
  var SETTLE_MS = 600;
  var still = false;
  var settleUntil = 0;
  var parked = null;
  var nativeFrame = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = function (fn) {
    if (!still || performance.now() < settleUntil) return nativeFrame(fn);
    parked = fn;
    return 0;
  };

  function wake(ms) {
    settleUntil = Math.max(settleUntil, performance.now() + ms);
    if (parked) {
      var fn = parked;
      parked = null;
      nativeFrame(fn);
    }
  }

  if (compact) document.documentElement.classList.add('compacto');
  if (params.get('tema') === 'claro') document.documentElement.setAttribute('data-theme', 'light');

  function show(id) {
    if (typeof GM !== 'undefined' && GM[id]) {
      play(id);
      if (still) wake(GM[id].dur ? GM[id].dur * 1000 + 100 : SETTLE_MS);
    }
  }

  function step() {
    var id = ROUND[index % ROUND.length];
    index++;
    show(id);
    var gesture = GM[id];
    var ms = gesture && gesture.dur ? gesture.dur * 1000 + 1500 : 5000;
    timer = setTimeout(step, Math.max(3500, ms));
  }

  function startRound() {
    stopRound();
    index = 0;
    step();
  }

  function stopRound() {
    clearTimeout(timer);
    timer = null;
  }

  window.addEventListener('message', function (event) {
    if (event.source !== window.parent) return;
    var data = event.data;
    if (!data || typeof data !== 'object') return;
    if (data.type === 'clawdin:gesture' && typeof data.id === 'string') {
      stopRound();
      show(data.id);
    } else if (data.type === 'clawdin:cycle') {
      if (!reduceMotion) startRound();
    } else if (data.type === 'clawdin:theme') {
      document.documentElement.setAttribute('data-theme', data.theme === 'light' ? 'light' : 'dark');
      if (still) wake(SETTLE_MS);
    } else if (data.type === 'clawdin:still') {
      stopRound();
      still = true;
      if (typeof nb === 'number') nb = Infinity; // sin parpadeo: no se congela con los ojos cerrados
      wake(SETTLE_MS);
    }
  });

  if (first && GM[first]) show(first);
  else if (compact && !reduceMotion) startRound();

  if (window.parent !== window) {
    window.parent.postMessage({
      type: 'clawdin:ready',
      gestures: GL.map(function (g) { return { id: g.id, label: g.l, category: g.c }; }),
    }, '*');
  }
})();
