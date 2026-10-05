// AudioWorklet de la sección Hablar: copia lo que entra del micrófono y se lo
// pasa a la página (talk.js) en bloques de 512 muestras, a la frecuencia del
// AudioContext (16 kHz si el navegador lo deja). No codifica ni manda nada:
// eso lo hace la página, y sólo mientras apretás el botón.
//
// Arranca callado: la página le avisa {capture: true} al apretar y {capture: false}
// al terminar el turno, así entre turnos no le pasa bloques que va a tirar.
//
// Corre en el hilo de audio (AudioWorkletGlobalScope): sin import ni DOM.

const BLOCK = 512;

class ClawdinCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(BLOCK);
    this.fill = 0;
    this.capture = false;
    this.port.onmessage = (event) => {
      const on = Boolean(event.data && event.data.capture);
      if (on && !this.capture) this.fill = 0; // un turno nuevo no arrastra el final del anterior
      this.capture = on;
    };
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (this.capture && channel && channel.length) {
      let offset = 0;
      while (offset < channel.length) {
        const take = Math.min(BLOCK - this.fill, channel.length - offset);
        this.block.set(channel.subarray(offset, offset + take), this.fill);
        this.fill += take;
        offset += take;
        if (this.fill === BLOCK) {
          this.port.postMessage(this.block, [this.block.buffer]);
          this.block = new Float32Array(BLOCK);
          this.fill = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor('clawdin-capture', ClawdinCapture);
