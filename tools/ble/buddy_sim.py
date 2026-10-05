"""Hace de Claude Desktop por BLE para probar Clawdin con la placa.

    python tools/ble/buddy_sim.py                      # escanea, conecta y corre el escenario
    python tools/ble/buddy_sim.py --hint "rm -rf build" # un permiso destructivo
    python tools/ble/buddy_sim.py --scan                # sólo lista lo que ve
    python tools/ble/buddy_sim.py --unpair              # le pide a Clawdin que borre los bonds
    python tools/ble/buddy_sim.py --no-response --burst 5 # sin respuesta y 5 turn de 4 KB seguidos

Qué hace (lo mismo que Claude Desktop, ver docs/ble.md):
  1. Busca un aparato que se llame "Claude Clawdin" (o --name) y anuncie el
     servicio Nordic UART, y se conecta.
  2. Se suscribe a TX y manda owner, la hora y status (muestra lo que contesta).
  3. Manda fotos del estado cada 10 s y, a los pocos segundos, una con un
     permiso pendiente (--tool, --hint). Espera --wait segundos a que lo
     apruebes (giro por el anillo) o lo rechaces (deslizar hacia abajo o BOOT
     1 s) en el aparato, y muestra la decisión.
  4. Manda una foto sin permiso, un fin de turno, un folder push (tiene que
     dar ok:false) y status otra vez.

Emparejar: Clawdin pide LE Secure Connections con clave. La primera vez, la
clave de 6 dígitos aparece en la pantalla redonda.
  - Windows: emparejalo antes en Configuración -> Bluetooth y dispositivos ->
    Agregar dispositivo -> Bluetooth -> "Claude Clawdin", y escribí la clave.
    Si después lo emparejás con Claude Desktop, usá "Quitar dispositivo" y
    volvé a emparejar desde ahí.
  - macOS: el sistema pide la clave solo al primer acceso.
  - Linux (BlueZ): bluetoothctl -> pair <MAC> antes de correr esto.

Necesita bleak, que no viene con el venv del repo:
    python -m venv .venv-ble
    .venv-ble\\Scripts\\python.exe -m pip install bleak        (Windows)
    .venv-ble/bin/python -m pip install bleak                  (Linux, macOS)
La lógica sin radio está en buddy_proto.py (la prueban tools/ble/tests).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import buddy_proto as bp  # noqa: E402

INSTALL_HINT = """Falta bleak (el Bluetooth LE de Python). Instalalo en un venv aparte:
    python -m venv .venv-ble
    .venv-ble\\Scripts\\python.exe -m pip install bleak        (Windows)
    .venv-ble/bin/python -m pip install bleak                  (Linux, macOS)
y corré este script con ese python."""


def load_bleak():
    """Devuelve el módulo bleak, o None si no está instalado."""
    try:
        import bleak  # type: ignore
    except ImportError:
        return None
    return bleak


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", default=bp.DEVICE_NAME, help="nombre del aparato (por defecto %(default)r)")
    parser.add_argument("--address", help="MAC (o id en macOS) para no escanear")
    parser.add_argument("--scan", action="store_true", help="sólo listar los aparatos que se ven")
    parser.add_argument("--scan-timeout", type=float, default=8.0, help="segundos de escaneo")
    parser.add_argument("--id", default="req_sim_0001", help="id del permiso")
    parser.add_argument("--tool", default="Bash", help="herramienta del permiso")
    parser.add_argument("--hint", default="npm test", help="comando del permiso")
    parser.add_argument("--wait", type=float, default=45.0, help="segundos para decidir en el aparato")
    parser.add_argument("--owner", default="Ezequiel", help="nombre del dueño que se manda")
    parser.add_argument("--no-time", action="store_true", help="no mandar la hora")
    parser.add_argument("--unpair", action="store_true", help="mandar unpair (borra los bonds) y salir")
    parser.add_argument("--no-response", action="store_true",
                        help="escribir sin respuesta (write without response), como puede hacer Claude Desktop: "
                             "si el aparato pierde algo, la PC no se entera")
    parser.add_argument("--burst", type=int, default=0, metavar="N",
                        help="después del permiso, mandar N eventos turn de casi 4 KB seguidos (para ver si la "
                             "cola del aparato aguanta; mirá 'Cola de BLE llena' en su log)")
    return parser.parse_args(argv)


class Session:
    """La conexión con Clawdin: escribe líneas partidas al MTU y junta las respuestas."""

    def __init__(self, client, mtu: int, response: bool = True):
        self.client = client
        self.mtu = mtu
        self.response = response
        self.reader = bp.LineReader()
        self.replies: list[bp.Reply] = []
        self.changed = asyncio.Event()

    def on_notify(self, _sender, data: bytearray) -> None:
        for line in self.reader.feed(bytes(data)):
            reply = bp.parse_reply(line)
            self.replies.append(reply)
            show_reply(reply)
            self.changed.set()

    async def send(self, message: dict) -> None:
        payload = bp.encode(message)
        for piece in bp.chunks(payload, self.mtu):
            await self.client.write_gatt_char(bp.NUS_RX, piece, response=self.response)

    async def wait_for(self, predicate, timeout: float):
        deadline = time.monotonic() + timeout
        while True:
            for reply in self.replies:
                if predicate(reply):
                    return reply
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self.changed.clear()
            try:
                await asyncio.wait_for(self.changed.wait(), timeout=min(remaining, 1.0))
            except asyncio.TimeoutError:
                pass


def show_reply(reply: bp.Reply) -> None:
    if reply.kind == "permission":
        print(f"  <- permiso {reply.prompt_id}: {reply.decision}")
    elif reply.kind == "ack" and reply.cmd == "status":
        problems = bp.check_status(reply)
        print(f"  <- status: {bp.describe_status(reply)}" + (f"  PROBLEMAS: {problems}" if problems else ""))
    elif reply.kind == "ack":
        extra = f" ({reply.error})" if reply.error else ""
        print(f"  <- ack {reply.cmd}: {'ok' if reply.ok else 'NO'}{extra}")
    else:
        print(f"  <- {reply.kind}: {reply.raw[:200]}")


async def find_device(bleak, args):
    print(f"Buscando '{args.name}' ({args.scan_timeout:.0f} s)...")
    found = await bleak.BleakScanner.discover(timeout=args.scan_timeout, return_adv=True)
    candidates = []
    for device, adv in found.values():
        name = adv.local_name or device.name or ""
        uuids = [u.lower() for u in (adv.service_uuids or [])]
        has_nus = bp.NUS_SERVICE in uuids
        if args.scan:
            if name.startswith(bp.NAME_PREFIX) or has_nus:
                print(f"  {device.address}  {name or '(sin nombre)'}  RSSI {adv.rssi}  NUS={'sí' if has_nus else 'no'}")
            continue
        if name == args.name:
            candidates.append((adv.rssi, device))
    if args.scan:
        return None
    if not candidates:
        print("No lo encontré. ¿Está prendido y sin otra conexión? Probá con --scan.")
        return None
    candidates.sort(key=lambda c: c[0], reverse=True)
    return candidates[0][1]


async def run(bleak, args) -> int:
    target = args.address
    if target is None:
        device = await find_device(bleak, args)
        if device is None:
            return 0 if args.scan else 1
        target = device
    async with bleak.BleakClient(target) as client:
        mtu = getattr(client, "mtu_size", bp.DEFAULT_MTU) or bp.DEFAULT_MTU
        print(f"Conectado (MTU {mtu}). Si es la primera vez, el sistema te pide la clave que muestra Clawdin.")
        session = Session(client, mtu, response=not args.no_response)
        await client.start_notify(bp.NUS_TX, session.on_notify)

        if args.unpair:
            await session.send(bp.command("unpair"))
            reply = await session.wait_for(lambda r: r.kind == "ack" and r.cmd == "unpair", 5.0)
            print("Bonds borrados en Clawdin." if reply and reply.ok else "No contestó el unpair.")
            return 0 if reply and reply.ok else 1

        # Lo que el aparato manda a la compu: destructivo, o que no entra entero en el cartel.
        destructive = looks_destructive(args.hint) or not bp.fits_banner(args.tool, args.hint)
        steps = bp.scenario(args.id, args.tool, args.hint, owner=args.owner, with_time=not args.no_time)
        for step in steps:
            await asyncio.sleep(step.delay_s)
            print(f"-> {step.note}")
            await session.send(step.message)
        if args.burst > 0:
            print(f"-> {args.burst} eventos turn de casi 4 KB seguidos"
                  f" ({'sin' if args.no_response else 'con'} respuesta)")
            for event in bp.burst_turns(args.burst):
                await session.send(event)

        print(f"Esperando la decisión en el aparato ({args.wait:.0f} s): girá el dedo por el borde para "
              "aprobar o deslizá hacia abajo para rechazar.")
        deadline = time.monotonic() + args.wait
        decision = None
        while time.monotonic() < deadline and decision is None:
            reply = await session.wait_for(lambda r: r.kind == "permission" and r.prompt_id == args.id,
                                           min(bp.KEEPALIVE_S, deadline - time.monotonic()))
            if reply is not None:
                decision = reply.decision
                break
            # Mientras tanto, la PC repite la foto (keepalive).
            await session.send(bp.snapshot(2, 1, 1, msg=f"approve: {args.tool}", tokens=12500,
                                           tokens_today=3900, prompt_obj=bp.prompt(args.id, args.tool, args.hint)))
        print(f"Decisión: {bp.describe_decision(decision, destructive)}")

        for step in bp.after_decision_steps():
            if not step.message:
                continue
            await asyncio.sleep(step.delay_s)
            print(f"-> {step.note}")
            await session.send(step.message)
        await asyncio.sleep(2.0)
        problems = [p for r in session.replies if r.kind == "ack" and r.cmd == "status" for p in bp.check_status(r)]
        bad_once = decision == "once" and destructive
        await client.stop_notify(bp.NUS_TX)
        return 1 if problems or bad_once else 0


def looks_destructive(hint: str) -> bool:
    """Lo mínimo para avisar en el resumen; el que decide es el aparato."""
    text = hint.lower()
    return any(pattern in text for pattern in ("rm -r", "rm -f", "--force", "reset --hard", "remove-item",
                                                "rd /s", "del /f", "mkfs", "dd if=", "format "))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    bleak = load_bleak()
    if bleak is None:
        print(INSTALL_HINT, file=sys.stderr)
        return 2
    try:
        return asyncio.run(run(bleak, args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
