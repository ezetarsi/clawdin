# Bibliotecas de terceros del Studio

Copias tal cual de lo que la página antes cargaba de un CDN. Van servidas desde el mismo origen que el Studio: la página tiene el token y desde ahí se puede publicar firmware, así que no carga código de un CDN sin control de integridad.

| Archivo | Qué es | De dónde | SHA-256 | Licencia |
|---|---|---|---|---|
| `esptool-js-0.6.1/bundle.js` | [esptool-js](https://github.com/espressif/esptool-js) 0.6.1 (Espressif), el instalador por USB. Trae adentro los stubs de cada chip y pako 2.1.0. | `https://cdn.jsdelivr.net/npm/esptool-js@0.6.1/bundle.js` (el `bundle.js` del paquete de npm) | `ef7d5a237d3f273ecf546bcee65dddad90bd82cf02f22a980d1537e0cd79a152` | Apache-2.0 (pako: MIT y Zlib) |

`studio/test/static.test.mjs` controla que el archivo tenga ese SHA-256 y `.gitattributes` lo marca como binario (`-text`) para que git no le cambie los finales de línea.

Para actualizarlo: bajá el `bundle.js` de la versión nueva, revisalo, reemplazá la carpeta, y cambiá la versión y el SHA-256 en `js/flasher.js`, en este archivo y en el test.

ESP Web Tools (el plan B del instalador) todavía se carga de `unpkg.com`, sólo cuando alguien lo pide y sólo de la carpeta `esp-web-tools@10.4.0/dist/web/` (la CSP no deja cargar nada más de unpkg). Para traerlo acá también hacen falta todos sus pedazos (`install-button.js` importa otros archivos de esa carpeta).
