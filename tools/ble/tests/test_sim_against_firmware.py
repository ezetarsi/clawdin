"""buddy_proto.py (lo que manda el simulador) contra el núcleo BLE del firmware.

Compila tools/ble/tests/buddy_link_cli.cc con zig c++ (el mismo compilador de la
suite fw-host): BuddyLink y el GestureDirector de verdad, sin radio. Así lo que
arma el simulador en Python y lo que entiende el aparato no se pueden separar.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

import buddy_proto as bp
from conftest import HERE, REPO

FIRMWARE = REPO / "firmware"
CLAWDIN = FIRMWARE / "clawdin"
OUT = REPO / "build" / "ble-tests"

SOURCES = [
    HERE / "buddy_link_cli.cc",
    CLAWDIN / "ble" / "json_lite.cc",
    CLAWDIN / "ble" / "line_assembler.cc",
    CLAWDIN / "ble" / "buddy_protocol.cc",
    CLAWDIN / "director" / "gesture_director.cc",
    CLAWDIN / "director" / "destructive_command.cc",
    CLAWDIN / "director" / "motion_classifier.cc",
]


@pytest.fixture(scope="module")
def cli():
    pytest.importorskip("ziglang", reason="falta ziglang (está en tools/ci/requirements-dev.txt)")
    OUT.mkdir(parents=True, exist_ok=True)
    exe = OUT / ("buddy_link_cli.exe" if os.name == "nt" else "buddy_link_cli")
    cmd = [sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O1", "-w",
           "-I", str(CLAWDIN / "ble"), "-I", str(CLAWDIN / "director")]
    cmd += [str(s) for s in SOURCES] + ["-o", str(exe)]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=OUT)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return exe


def run(exe, *items, chunk: int | None = None) -> list[dict]:
    """Corre el núcleo con mensajes de la PC (dicts) y órdenes '@...'; devuelve los eventos."""
    lines = []
    if chunk:
        lines.append(f"@chunk {chunk}")
    for item in items:
        if isinstance(item, str):
            lines.append(item)
        else:
            lines.append(bp.encode(item).decode("utf-8").rstrip("\n"))
    proc = subprocess.run([str(exe)], input="\n".join(lines) + "\n", capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert proc.returncode == 0, proc.stderr
    # split("\n") y no splitlines(): U+2028 adentro de un string no corta la línea.
    return [json.loads(line) for line in proc.stdout.split("\n") if line.strip()]


def replies(events) -> list[bp.Reply]:
    """Lo que el aparato le contesta a la PC, leído como lo lee el simulador."""
    reader = bp.LineReader()
    out = []
    for ev in events:
        if ev["ev"] == "send":
            for line in reader.feed((ev["line"] + "\n").encode("utf-8")):
                out.append(bp.parse_reply(line))
    return out


CONNECT = ("@connect", "@secure")


def test_the_simulator_scenario_is_understood_by_the_firmware(cli):
    steps = bp.scenario("req_sim_1", "Bash", "npm test", owner="Ezequiel")
    events = run(cli, *CONNECT, *[s.message for s in steps], "@advance 700", "@ring",
                 *[s.message for s in bp.after_decision_steps() if s.message], chunk=20)
    kinds = [e["ev"] for e in events]
    assert {"owner", "clock", "heartbeat", "tokens", "decision", "turn"} <= set(kinds)
    assert next(e for e in events if e["ev"] == "owner")["name"] == "Ezequiel"
    got = replies(events)
    # owner, status, permiso, char_begin (ok:false), status
    assert [r.kind for r in got] == ["ack", "ack", "permission", "ack", "ack"]
    assert bp.check_ack(got[0], "owner") == [] and got[0].ok is True
    assert bp.check_status(got[1]) == [] and got[1].obj["data"]["owner"] == "Ezequiel"
    assert bp.find_decision(got, "req_sim_1") == "once"
    assert got[3].cmd == "char_begin" and got[3].ok is False and got[3].error
    assert bp.check_status(got[4]) == [] and got[4].obj["data"]["stats"]["appr"] == 1
    assert events[-1]["ev"] == "end" and events[-1]["invalid"] == 0


@pytest.mark.parametrize("hint", ["rm -rf build", "git push -f origin main", "git reset --hard",
                                  "Remove-Item -Recurse -Force .\\dist", "del /f /s *.log"])
def test_destructive_prompts_from_the_simulator_are_never_approved(cli, hint):
    prompt = bp.prompt("req_bad", "Bash", hint)
    events = run(cli, *CONNECT, bp.snapshot(1, 0, 1, prompt_obj=prompt), "@advance 700", "@ring",
                 "@advance 3000", "@ring", "@decide req_bad approved", "@decide req_bad needs_pc")
    hb = next(e for e in events if e["ev"] == "heartbeat")
    assert hb["prompt"]["needs_pc"] is True
    decisions = [e for e in events if e["ev"] == "decision"]
    assert [d["outcome"] for d in decisions[:2]] == ["needs_pc", "needs_pc"]  # el giro va a la compu
    assert {d["result"] for d in decisions} <= {"left_to_pc", "blocked"}
    assert any(d["result"] == "blocked" for d in decisions)  # el "approved" a mano tampoco pasa
    assert bp.find_decision(replies(events), "req_bad") is None
    # Rechazar sí.
    events = run(cli, *CONNECT, bp.snapshot(1, 0, 1, prompt_obj=prompt), "@advance 700", "@swipe")
    assert bp.find_decision(replies(events), "req_bad") == "deny"


# La regla del cartel, igual que por el relay (prompt_banner.h): "Bash: " + 29
# caracteres es justo lo que entra.
@pytest.mark.parametrize("tool,hint,approvable", [
    ("Bash", "x" * 29, True),                                   # justo el largo máximo
    ("Bash", "x" * 30, False),                                  # uno más
    ("Bash", "npm run build -- --watch=false --coverage", False),  # antes se aprobaba cortado
    ("Bash", "ñ" * 29, True),                                   # UTF-8: un carácter cada una
    ("Bash", "ñ" * 30, False),
    ("Bash", "npm test\nnpm run x", False),                     # caracteres de control
    ("", "npm test", False),                                    # sin herramienta
    ("   ", "npm test", False),                                 # herramienta en blanco
    ("mcp__gh__list_repos", "", False),                         # sin texto: igual que por el relay
    ("Bash", "echo \U0001f980", False),                         # la fuente lo dibuja '?'
    ("Bash", "ls​ -la", False),                            # invisible
    ("Bash", "ls –la", True),                              # la raya se dibuja '-'
])
def test_what_does_not_fit_the_banner_goes_to_the_pc(cli, tool, hint, approvable):
    assert bp.fits_banner(tool, hint) == approvable  # el simulador sabe lo mismo que el aparato
    prompt = bp.prompt("req_long", tool, hint)
    events = run(cli, *CONNECT, bp.snapshot(1, 0, 1, prompt_obj=prompt), "@advance 700", "@ring",
                 "@decide req_long approved")
    hb = next(e for e in events if e["ev"] == "heartbeat")
    assert hb["prompt"]["needs_pc"] is (not approvable)
    decisions = [e for e in events if e["ev"] == "decision"]
    if approvable:
        assert decisions[0]["outcome"] == "approved"
        assert bp.find_decision(replies(events), "req_long") == "once"
    else:
        assert decisions[0]["outcome"] == "needs_pc"  # el giro va a la compu
        assert decisions[1]["result"] == "blocked"    # y un "approved" a mano no pasa
        assert bp.find_decision(replies(events), "req_long") is None
        # Rechazar sí.
        events = run(cli, *CONNECT, bp.snapshot(1, 0, 1, prompt_obj=prompt), "@advance 700", "@swipe")
        assert bp.find_decision(replies(events), "req_long") == "deny"


def test_fits_banner_shared_vectors():
    # Los mismos casos que corren fw-host (PromptFitsBanner) y relay (el hook).
    data = json.loads((CLAWDIN / "tests" / "banner_vectors.json").read_text(encoding="utf-8"))
    assert data["max_chars"] == bp.BANNER_MAX_CHARS
    shown = {cp for lo, hi in data["shown_beyond_ascii"] for cp in range(lo, hi + 1)}
    assert shown == set(bp.BANNER_SHOWN_BEYOND_ASCII)
    wrong = [(c["tool"], c["hint"]) for c in data["cases"] if bp.fits_banner(c["tool"], c["hint"]) != c["fits"]]
    assert wrong == []


def test_banner_limit_is_the_firmware_one():
    import re
    header = (CLAWDIN / "director" / "prompt_banner.h").read_text(encoding="utf-8")
    match = re.search(r"kBannerMaxChars = (\d+);", header)
    assert match and int(match.group(1)) == bp.BANNER_MAX_CHARS


def test_ids_with_escapes_come_back_exactly(cli):
    weird = 'req_"ñ"\\/ x'
    events = run(cli, *CONNECT, bp.snapshot(1, 0, 1, prompt_obj=bp.prompt(weird, "Bash", "ls")),
                 "@advance 700", "@ring")
    assert bp.find_decision(replies(events), weird) == "once"


def test_without_encryption_nothing_happens(cli):
    events = run(cli, "@connect", bp.command("status"), bp.snapshot(1, 0, 1, prompt_obj=bp.prompt("p", "Bash", "ls")))
    assert [e["ev"] for e in events] == ["end"]
    assert events[-1]["unencrypted_bytes"] > 0


def test_silence_and_disconnection(cli):
    events = run(cli, *CONNECT, bp.snapshot(1, 1, 0), "@advance 29000", bp.command("status"), "@advance 1100")
    assert [e["ev"] for e in events].count("lost") == 1
    events = run(cli, *CONNECT, bp.snapshot(1, 1, 0), "@disconnect", "@advance 40000")
    assert [e["ev"] for e in events].count("lost") == 1


def test_giant_and_broken_lines_from_the_pc(cli):
    huge = bp.snapshot(1, 1, 0, entries=["x" * 9000])
    events = run(cli, *CONNECT, huge, "{roto", bp.command("name", name="Clawd"), chunk=182)
    end = events[-1]
    assert end["dropped_long"] == 1 and end["invalid"] == 1
    got = replies(events)
    assert len(got) == 1 and got[0].cmd == "name" and got[0].ok is True
