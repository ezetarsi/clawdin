# Clawdin en la Waveshare ESP32-S3-Touch-AMOLED-1.75C

La variante C de la placa. El código es el mismo de [`clawdin-amoled-1.75`](../clawdin-amoled-1.75/README.md): su `config.h` elige los pines de la C con `CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C` (audio MCLK, reset de la pantalla y del táctil). Esta carpeta sólo tiene su `config.json`.

Va en una carpeta aparte para que el firmware reporte otro `BOARD_TYPE` (`clawdin-amoled-1.75c`, que xiaozhi saca del `"type"` de `config.json`). El OTA de xiaozhi-server busca las actualizaciones por ese modelo (`data/bin/<modelo>_<versión>.bin`): con el mismo tipo, una placa 1.75 podía recibir firmware de la 1.75C y al revés, y con los pines equivocados se quedan sin audio y sin pantalla.

`firmware/clawdin/tools/install_into_xiaozhi.py` arma `main/boards/clawdin-amoled-1.75c/` con los archivos de `clawdin-amoled-1.75` más este `config.json` (y este README).
