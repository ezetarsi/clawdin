"""Arranca la API de Clawdin Studio.

    STUDIO_TOKEN=... STUDIO_DATA_DIR=... python -m clawdin.studio_api
    python -m clawdin.studio_api --check     # sólo valida la configuración

Ver README.md para las variables de entorno.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import List, Optional

from .config import ConfigError, StudioConfig


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m clawdin.studio_api", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="validar la configuración y salir")
    parser.add_argument("--host", default=None, help="pisa STUDIO_HOST")
    parser.add_argument("--port", type=int, default=None, help="pisa STUDIO_PORT")
    args = parser.parse_args(argv)

    try:
        config = StudioConfig.from_env()
    except ConfigError as exc:
        print(f"Clawdin Studio: {exc}", file=sys.stderr)
        return 2

    host = args.host or config.host
    port = args.port or config.port
    static_ok = config.static_dir is not None and (config.static_dir / "index.html").is_file()
    print(f"Clawdin Studio: datos en {config.data_dir}", file=sys.stderr)
    print(f"Clawdin Studio: OTA en {config.ota_bin_dir} (modelo {config.board})", file=sys.stderr)
    if config.expected_ota_url:
        print(f"Clawdin Studio: sólo acepta firmware que pregunte a {config.expected_ota_url}", file=sys.stderr)
    else:
        print("Clawdin Studio: AVISO: sin CLAWDIN_DOMAIN ni STUDIO_EXPECTED_OTA_URL no se puede subir firmware "
              "(no hay contra qué controlar su URL de OTA)", file=sys.stderr)
    print(f"Clawdin Studio: página en {config.static_dir}" + ("" if static_ok else " (falta index.html)"), file=sys.stderr)
    if not config.allowed_origins:
        print("Clawdin Studio: CORS sólo para el mismo origen (STUDIO_ORIGIN vacío)", file=sys.stderr)
    if config.voice_ws_url:
        print(f"Clawdin Studio: Hablar entra al server de voz por {config.voice_ws_url}", file=sys.stderr)
    else:
        print("Clawdin Studio: Hablar está apagado (STUDIO_VOICE_WS_URL=none)", file=sys.stderr)
    if args.check:
        print("Clawdin Studio: configuración OK", file=sys.stderr)
        return 0

    from aiohttp import web

    from .access_log import StudioAccessLogger
    from .app import create_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Sin la query de las URLs en el log (el ticket de Hablar va ahí).
    web.run_app(create_app(config), host=host, port=port, print=None, access_log_class=StudioAccessLogger)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
