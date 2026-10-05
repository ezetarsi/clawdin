# CI del firmware

El firmware de Clawdin se compila en GitHub Actions, no en la PC: no hace falta instalar ESP-IDF. Cada compilación deja la imagen completa para grabar por USB, la app para actualizar por OTA, el manifiesto de ESP Web Tools y un `version.json` con la versión y los cambios. Con un tag `v*`, además, publica una release.

| Archivo | Qué hace |
|---|---|
| `.github/workflows/firmware.yml` | Compila con ESP-IDF 6.1 y, con un tag, publica la release |
| `.github/workflows/tests.yml` | Los tests de la PC en Linux con `tools/run_tests.py` (Python, C++ con zig, Node, Clawdin Studio y los de esta carpeta), y `docker compose config` y `caddy validate` del deploy |
| `upstream.env` | Los commits fijados de xiaozhi-esp32 y xiaozhi-esp32-server, y la versión de ESP-IDF |
| `overlay.sh` | Arma un xiaozhi-esp32 con Clawdin adentro, listo para compilar |
| `build_in_idf.sh` | Compila con el `scripts/build.py` de xiaozhi (adentro del contenedor de Espressif) |
| `release_meta.py` | Calcula la versión y arma el paquete (`manifest.json`, `version.json`, notas) |
| `fetch_upstream.sh` | Baja un upstream en su commit fijado |
| `requirements-dev.txt` | Lo que necesitan los tests en Python 3.12 |
| `requirements-studio-image.txt` | Las versiones de la imagen del server (Python 3.10, aiohttp 3.13) para los tests de la API del Studio |
| `tests/` | Tests de todo lo anterior |

## Qué tenés que configurar en GitHub

Dos cosas, en *Settings → Secrets and variables → Actions*. Sin cualquiera de las dos, **ningún build sale** (ni de `main` ni de un tag):

1. La variable del repo **`CLAWDIN_OTA_URL`** (*Variables → New repository variable*), con la URL de OTA de tu servidor, por ejemplo `https://clawdin.tudominio.com/xiaozhi/ota/`. No es un secreto (va adentro del firmware), por eso es una variable.
   - Tiene que ser `https://`. Por `http://` alguien en el medio podría cambiar la respuesta del chequeo de versión. Para probar en la red local (`deploy/docker-compose.lan.yml`, `http://<IP>:8003/xiaozhi/ota/`) existe la variable `CLAWDIN_OTA_ALLOW_HTTP=true`, que sólo vale para compilaciones de `main`, nunca para un tag.
   - Sólo acepta caracteres comunes de URL (sin espacios, comillas, `?`, `&` ni `$`).
   - Por qué es obligatoria: sin ella el firmware le pregunta a la nube de xiaozhi (`api.tenclass.net`). Después del primer chequeo exitoso xiaozhi marca la app como buena y desde ahí sólo le hace caso a ese servidor, que le puede mandar cualquier firmware. El Studio tampoco acepta un firmware cuya URL de OTA no sea la suya.
2. El secret **`CLAWDIN_SIGNING_KEY`** (*Secrets → New repository secret*): la clave privada con la que se firma la app, RSA-3072 en PEM. Se genera una vez:

   ```bash
   openssl genrsa -out clawdin_signing_key.pem 3072
   ```

   Pegá el archivo entero (con las líneas `-----BEGIN` y `-----END`) como valor del secret y **guardá una copia fuera de GitHub** (un gestor de contraseñas). No la subas al repo (`.gitignore` ya ignora `*.pem`).
   - Qué hace: la app sale firmada (el esquema de secure boot v2 del ESP32-S3, pero sin secure boot por hardware: no se queman eFuses y la placa se puede seguir grabando por USB). El firmware sólo acepta por OTA apps firmadas con una clave del bloque de firma de la app que está corriendo: quien tenga el token del Studio o acceso a `data/bin` ya no puede mandarle cualquier cosa.
   - Si la perdés: las placas no aceptan más actualizaciones por OTA. Generá otra, cargala y grabá las placas por USB con un build nuevo (la imagen completa se graba igual, con o sin firma).
   - Si se filtra: cambiala y grabá las placas por USB con un build firmado con la nueva.

## Cuándo compila

| Evento | Qué pasa |
|---|---|
| Push a `main` que toca `firmware/**`, `tools/ci/**` o el workflow | Compila la placa `clawdin-amoled-1.75` y sube el artefacto |
| *Actions → Firmware → Run workflow* | Lo mismo, y se puede elegir la variante `clawdin-amoled-1.75c` |
| Push de un tag `v*` | Corre todos los tests, compila y crea la release con los archivos |

Un push nuevo a `main` cancela la compilación anterior que siga corriendo; un tag nunca se cancela.

Cada variante es una carpeta de `main/boards` con su `config.json` y reporta su propio `BOARD_TYPE` (`clawdin-amoled-1.75` o `clawdin-amoled-1.75c`): es el modelo por el que el OTA de xiaozhi-server busca las actualizaciones, así que una placa nunca recibe el firmware de la otra (tienen pines distintos).

## Cómo publicar una versión

```
git tag v0.2.0
git push origin v0.2.0
```

El tag tiene que ser `vX.Y.Z`, con números de hasta 5 cifras y sin ceros a la izquierda. Cualquier otra cosa (`v1.0`, `v1.0-rc1`, `v1`, `v1.2.3.4`) hace fallar el workflow: el aparato sólo sabe comparar números separados por puntos (`Ota::ParseVersion` en `main/ota.cc` de xiaozhi), y con dos números las compilaciones de `main` (`1.0.5`) quedarían más nuevas que la versión siguiente (`1.0.1`), así que los aparatos con una de `main` nunca la tomarían.

Una release no se pisa: si el tag ya tiene release (por ejemplo, corriste el workflow con la otra variante sobre el mismo tag), el job falla. Para volver a publicarla, borrala en GitHub y corré el workflow de nuevo.

## Versiones

| Commit | Versión | Ejemplo |
|---|---|---|
| Con un tag `vX.Y.Z` | `X.Y.Z` | `0.2.0` |
| Después del último tag | `<tag>.<commits desde el tag>` | `0.2.0.5` |
| Sin ningún tag todavía | `0.0.0.<commits>` | `0.0.0.12` |

Las de `main` quedan entre dos versiones: `0.2.0.5` es más nueva que `0.2.0` y más vieja que `0.2.1`, con la misma comparación que hace el aparato. La versión se graba en el firmware como `PROJECT_VER` (si no, el aparato diría `2.5.1`, la de xiaozhi, y nunca tomaría una `0.x` como actualización), y antes de publicar se verifica que la app compilada la tenga adentro.

## Qué sale de cada compilación

El artefacto se llama `clawdin-firmware-<variante>-<versión>` (y la release tiene los mismos archivos):

| Archivo | Para qué |
|---|---|
| `<variante>-merged-<versión>.bin` | Imagen completa para grabar por USB en el offset 0x0 (`merged-binary.bin` de xiaozhi). Deja la memoria como recién grabada: se pierden el WiFi y lo que Clawdin guarda (tokens, modo). |
| `<variante>_<versión>.bin` | La app sola (`xiaozhi.bin`, firmada), la que baja el aparato por OTA. Con este nombre va directo a `data/bin` de xiaozhi-server, que busca `<modelo>_<versión>.bin` (el modelo es la variante). |
| `manifest.json` | Manifiesto de ESP Web Tools: chip `ESP32-S3`, la imagen completa en el offset 0. |
| `version.json` | Versión, commit, fecha, changelog y sumas SHA-256 (detalle abajo). |
| `CHANGELOG.md` | Las notas de la versión (también van al resumen de la corrida y a la release). |
| `SHA256SUMS` | Las sumas de todo lo anterior. |

Además, un artefacto `...-debug` (14 días) con el ELF de la app y del bootloader, `sdkconfig`, `flasher_args.json`, `dependencies.lock` y el log completo de ESP-IDF, para leer un backtrace o ver qué versiones de componentes entraron.

### `version.json`

Es lo que lee la subida del Studio (`server/clawdin/studio_api/firmware.py`); los tests de esta carpeta lo pasan por ese mismo parser.

```json
{
  "schema": 1,
  "version": "0.2.0",
  "board": "clawdin-amoled-1.75",
  "variant": "clawdin-amoled-1.75",
  "chip": "esp32s3",
  "language": "es-ES",
  "date": "2026-10-05T12:00:00Z",
  "commit": "<sha completo de este repo>",
  "ref": "v0.2.0",
  "tag": "v0.2.0",
  "release": true,
  "previous_tag": "v0.1.0",
  "changelog": ["La cara parpadea mejor (abc1234)"],
  "commits": [{"sha": "abc1234", "date": "2026-10-04", "subject": "La cara parpadea mejor"}],
  "idf_version": "v6.1",
  "xiaozhi_commit": "0d576d3d4c049c6f55eaf879725dc23e516511b4",
  "ota_url": "https://clawdin.tudominio.com/xiaozhi/ota/",
  "signed": true,
  "signing_key_sha256": "<sha256 de la clave pública del bloque de firma>",
  "run_id": "123", "run_url": "https://github.com/.../actions/runs/123", "workflow": "Firmware",
  "files": {
    "merged": {"path": "clawdin-amoled-1.75-merged-0.2.0.bin", "offset": 0, "size": 0, "sha256": "..."},
    "app": {"path": "clawdin-amoled-1.75_0.2.0.bin", "size": 0, "sha256": "...", "flash_offset": 131072},
    "manifest": {"path": "manifest.json"}
  }
}
```

- `date` es la fecha de compilación (UTC) y `commit` es el sha de git.
- `changelog` son los commits (sin merges) desde el tag anterior que tocan `firmware/`, `tools/ci/` o `firmware.yml`: lo que cambia el binario. Como mucho 80, de hasta 150 caracteres cada uno (el Studio acepta 20.000 caracteres). `commits` es lo mismo con el detalle.
- `idf_version` sale de la app compilada (`esp_app_desc_t`).
- `ota_url` es la `CONFIG_OTA_URL` con la que se compiló. El Studio sólo acepta el build si es la URL de OTA de su servidor y si la app la tiene adentro.
- `signed` dice si la app trae el bloque de firma; `signing_key_sha256` identifica la clave (cambia si cambiás la clave).

### Para subirlo al Studio

En la página del Studio se puede elegir el `.zip` del artefacto entero: reconoce la imagen completa por el `merged` del nombre, la app por ser el otro `.bin`, y `version.json`.

## Qué controla antes de publicar

- `firmware.yml`: que estén `CLAWDIN_OTA_URL` (https) y `CLAWDIN_SIGNING_KEY`. La clave se escribe en un archivo del runner (nunca se muestra ni va a un artefacto) y se borra al terminar, falle lo que falle.
- `overlay.sh`: que xiaozhi esté en el commit fijado, que la versión y la URL de OTA sean válidas (https salvo `--allow-http`), que la clave sea una clave privada en PEM, y que las dos placas queden registradas en `main/CMakeLists.txt` y `main/Kconfig.projbuild`, cada una con su carpeta y su tipo.
- `build_in_idf.sh`: que `sdkconfig` tenga la placa de la variante, la URL de OTA pedida, los símbolos de la firma (si se pidió: un símbolo que Kconfig no conoce se ignora en silencio) y que `project_description.json` tenga la versión.
- `release_meta.py`: que el bootloader y la app sean para ESP32-S3, que la app dentro de la imagen completa (en la partición que arranca, según la tabla de 0x8000) sea byte por byte la de OTA, que la versión adentro de la app (`esp_app_desc_t`) sea la de este commit, que la app tenga adentro la URL de OTA de `sdkconfig`, que la variante reporte su propio tipo y, con `--require-signed` (la CI), que la app traiga el bloque de firma donde lo busca ESP-IDF y que sea de esta app (su SHA-256). La firma criptográfica la verifica el aparato.

## Cachés

- **ccache**, por variante y versión de ESP-IDF. ccache compara el compilador y lo que entra a cada archivo, así que reusarla no cambia el resultado.
- **Descargas del IDF Component Manager**, por versión de ESP-IDF y commit de xiaozhi.

No se cachean `build/` ni `managed_components/`: cada compilación arranca de cero.

## Usarlo en la PC

`overlay.sh` sirve igual en la PC (Git Bash en Windows, o Linux). Arma el árbol; compilarlo necesita ESP-IDF 6.1 cargado.

```bash
# Desde la raíz del repo. Baja xiaozhi-esp32 en el commit fijado:
bash tools/ci/overlay.sh --dest build/ci/xiaozhi-esp32 --version 0.2.0 \
    --ota-url https://clawdin.tudominio.com/xiaozhi/ota/ --signing-key ~/claves/clawdin_signing_key.pem

# O desde la copia de referencia de third_party, sin bajar nada (sólo la lee):
bash tools/ci/overlay.sh --from third_party/xiaozhi-esp32 --dest build/ci/xiaozhi-esp32 --force

# Con ESP-IDF cargado (export.sh), lo mismo que corre la CI (o clawdin-amoled-1.75c):
bash tools/ci/build_in_idf.sh build/ci/xiaozhi-esp32 clawdin-amoled-1.75 es-ES
```

`--force` sólo borra un destino que haya armado el mismo script (tiene el archivo `.clawdin-overlay`), y nunca escribe en `third_party`. Con `--signing-key`, la clave queda copiada en el árbol (`clawdin_signing_key.pem`, que `.gitignore` ignora): borrala al terminar. Sin `--signing-key` la app sale sin firmar y acepta cualquier firmware por OTA (sirve para probar en la mesa, no para una placa que vaya a recibir actualizaciones del VPS); sin `--ota-url`, el Studio no la acepta.

Para ver qué versión saldría del commit actual: `python tools/ci/release_meta.py version`.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest tools\ci\tests -q
# o, con el resto de las suites (es la suite "ci"):
.venv\Scripts\python.exe tools\run_tests.py --only ci
```

| Archivo | Qué prueba |
|---|---|
| `test_overlay.py` | `overlay.sh` contra `third_party/xiaozhi-esp32`, en `build/ci-overlay-test`: los archivos de upstream quedan iguales salvo los 4 que se parchean, los de Clawdin se copian tal cual (la 1.75C, con su propio `config.json`), la versión, la URL de OTA, la firma con una clave de mentira, y el `scripts/build.py` de xiaozhi ve las dos variantes, cada una con su tipo. Que `third_party` no cambie. Lo que rechaza: versiones y URLs inválidas, `http://` sin `--allow-http`, claves que no son claves privadas, destinos ajenos o en `third_party`, otro commit. |
| `test_build_in_idf.py` | `build_in_idf.sh` de punta a punta con un ESP-IDF de mentira: un `idf.py` falso hace que el `scripts/build.py` real de xiaozhi recorra todo (arma `sdkconfig` con la placa, el idioma y la URL de OTA, y los valida), con las dos variantes, y después se arma el paquete. No prueba que el código compile ni que firme. |
| `test_release_meta.py` | Versiones (con repos de git de prueba, también que `main` quede entre dos versiones), changelog, el paquete con imágenes sintéticas (la URL de OTA adentro de la app, la variante C con su modelo, una app con la forma de una firmada por espsecure), y el contrato con el Studio (su parser de `version.json`, su lector de la app, la URL de OTA y su clasificador de archivos en JS). |
| `test_workflows.py` | Que los workflows parseen, que existan las rutas que nombran, acciones fijadas, nada de `${{ }}` dentro de `run:`, permisos mínimos, cachés, versiones fijadas iguales a las de `third_party`, que `tests.yml` corra todas las suites de `tools/run_tests.py` (incluidas `studio` y `ci`), los tests del Studio con las versiones de la imagen y valide el deploy, que `firmware.yml` pida la URL de OTA y la clave para todo build y no pise releases, y los scripts (finales LF, `bash -n`). |
| `test_studio_pipeline.py` | De punta a punta sin placa: lo que arma `release_meta.py package` se sube con el código de verdad de la página del Studio (en Node) a la API de verdad, se marca para el OTA y queda en `data/bin` con el nombre que busca el OTA de xiaozhi-server. Necesita Node 22.2 o más nuevo. |
| `test_repo.py` | Lo que entraría con un `git add -A`: ningún archivo de más de 5 MB, nada con forma de clave (Anthropic, OpenAI, Groq, GitHub, AWS, claves privadas), `.env.example` sin valores en las variables secretas, y que `.gitignore` deje afuera `.env`, `.venv`, `build/`, `dist/`, `third_party/`, `node_modules/` y los binarios generados (`.bin`, `.elf`, `.zip`). |

Sin `third_party`, sin bash o sin Node, los tests que los necesitan se saltean. En la CI, `tests.yml` baja `third_party` con `fetch_upstream.sh` y corre todo con `tools/run_tests.py`.

## Qué no se pudo probar en la PC

- **La compilación con ESP-IDF.** Sólo se ve en GitHub: el contenedor `espressif/idf:v6.1`, `scripts/build.py`, el tamaño de la imagen y que el código de Clawdin compile y enlace de verdad (hasta ahora sólo compiló contra stubs).
- **La firma con ESP-IDF de verdad.** Los nombres de los símbolos (`CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT`, `..._RSA_SCHEME`, `..._ON_UPDATE_NO_SECURE_BOOT`, `CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES`, `CONFIG_SECURE_BOOT_SIGNING_KEY`) son los de ESP-IDF 5.x; si 6.1 cambió alguno, `build_in_idf.sh` falla con el nombre (no sale una app sin firmar). La app firmada crece hasta 64 KB (relleno y sector de firma). Que el aparato rechace por OTA una app sin firmar o con otra clave se ve recién con la placa.
- **Que la URL de OTA quede como texto en la app.** `Ota::GetCheckVersionUrl` la usa como literal (`CONFIG_OTA_URL`), así que tiene que estar en `.rodata` terminada en cero; `release_meta.py` y el Studio la buscan así. Se ve en la primera compilación real (si no estuviera, `release_meta.py package` falla con ese mensaje).
- **Los workflows en GitHub.** Se validan con los tests de arriba, pero la primera corrida real puede encontrar algo (permisos, cachés, la acción de Espressif).
- **Los tests de la PC en Linux.** Siempre corrieron en Windows; `tests.yml` es la primera vez en Linux.
- **Grabar por USB y el OTA de punta a punta**, con la placa.
