"""La lógica de buddy_sim.py que no necesita Bluetooth."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

import buddy_proto as bp
import buddy_sim
from conftest import BLE_DIR

# El ejemplo de status de REFERENCE.md, tal cual.
REFERENCE_STATUS = {
    "ack": "status",
    "ok": True,
    "data": {
        "name": "Clawd",
        "sec": True,
        "bat": {"pct": 87, "mV": 4012, "mA": -120, "usb": True},
        "sys": {"up": 8412, "heap": 84200},
        "stats": {"appr": 42, "deny": 3, "vel": 8, "nap": 12, "lvl": 5},
    },
}


def test_encode_is_one_compact_line_even_with_newlines_in_the_command():
    msg = bp.snapshot(1, 0, 1, prompt_obj=bp.prompt("req_1", "Bash", "cat <<EOF\nhola\nEOF"))
    data = bp.encode(msg)
    assert data.endswith(b"\n") and data.count(b"\n") == 1
    assert json.loads(data) == msg
    assert b" " not in bp.encode({"a": [1, 2]})  # compacto, como JSON.stringify
    assert "ñ".encode() in bp.encode({"x": "ñ"})  # UTF-8, sin \u


def test_snapshot_has_the_reference_fields_and_prompt_only_when_pending():
    plain = bp.snapshot(3, 1, 0, msg="ok", entries=["10:42 git push"], tokens=184502, tokens_today=31200)
    assert set(plain) == {"total", "running", "waiting", "msg", "entries", "tokens", "tokens_today"}
    with_prompt = bp.snapshot(3, 1, 1, prompt_obj=bp.prompt("req_abc123", "Bash", "rm -rf /tmp/foo"))
    assert with_prompt["prompt"] == {"id": "req_abc123", "tool": "Bash", "hint": "rm -rf /tmp/foo"}


@pytest.mark.parametrize("mtu", [23, 185, 247, 517])
def test_chunks_fit_the_mtu_and_rebuild_the_line(mtu):
    data = bp.encode(bp.snapshot(entries=["x" * 300]))
    pieces = bp.chunks(data, mtu)
    assert all(len(p) <= mtu - 3 for p in pieces)
    assert b"".join(pieces) == data
    reader = bp.LineReader()
    lines = [line for p in pieces for line in reader.feed(p)]
    assert [json.loads(line) for line in lines] == [json.loads(data)]


def test_line_reader_handles_crlf_empty_lines_and_giant_lines():
    reader = bp.LineReader(max_line=32)
    assert reader.feed(b'{"ack":"a"}\r\n\n{"ack"') == ['{"ack":"a"}']
    assert reader.feed(b':"b"}\n') == ['{"ack":"b"}']
    assert reader.feed(b"y" * 100) == []
    assert reader.feed(b'\n{"ok":1}\n') == ['{"ok":1}']
    assert reader.dropped == 1


def test_turn_events_over_4kb_are_dropped_like_the_desktop():
    small = bp.turn_event("assistant", [{"type": "text", "text": "a" * 100}])
    assert small is not None and small["evt"] == "turn"
    # 4 KB en bytes de UTF-8, no en caracteres.
    assert bp.turn_event("assistant", [{"type": "text", "text": "á" * 2100}]) is None
    assert bp.turn_event("assistant", [{"type": "text", "text": "a" * 5000}]) is None


def test_time_sync_uses_seconds_and_the_local_offset():
    msg = bp.time_sync(1775731234, -10800)
    assert msg == {"time": [1775731234, -10800]}
    now = bp.time_sync()
    assert isinstance(now["time"][0], int) and abs(now["time"][1]) <= 14 * 3600


def test_parse_replies():
    ack = bp.parse_reply('{"ack":"name","ok":true,"n":0}')
    assert ack.kind == "ack" and ack.cmd == "name" and ack.ok is True and bp.check_ack(ack, "name") == []
    bad = bp.parse_reply('{"ack":"char_begin","ok":false,"n":0,"error":"Clawdin no recibe archivos"}')
    assert bad.ok is False and bad.error == "Clawdin no recibe archivos"
    perm = bp.parse_reply('{"cmd":"permission","id":"req_1","decision":"once"}')
    assert perm.kind == "permission" and perm.prompt_id == "req_1" and perm.decision == "once"
    assert bp.find_decision([ack, perm], "req_1") == "once"
    assert bp.find_decision([ack, perm], "req_2") is None
    assert bp.parse_reply("no es json").kind == "invalid"
    assert bp.parse_reply("[1]").kind == "invalid"
    assert bp.check_ack(perm, "status")


def test_status_shape_checks():
    good = bp.parse_reply(json.dumps(REFERENCE_STATUS))
    assert bp.check_status(good) == []
    assert "cifrado" in bp.describe_status(good)
    minimal = bp.parse_reply('{"ack":"status","ok":true,"n":0,"data":{"name":"Clawdin","sec":false}}')
    assert bp.check_status(minimal) == []
    broken = json.loads(json.dumps(REFERENCE_STATUS))
    broken["data"]["bat"]["pct"] = 150
    broken["data"]["sec"] = "yes"
    broken["data"]["stats"]["appr"] = -1
    problems = bp.check_status(bp.parse_reply(json.dumps(broken)))
    assert len(problems) == 3
    assert bp.check_status(bp.parse_reply('{"ack":"status","ok":true}')) == ["status sin data"]


def test_scenario_is_what_the_desktop_sends_on_connect():
    steps = bp.scenario("req_9", "Bash", "npm test")
    kinds = [next(iter(s.message)) for s in steps]
    assert kinds[:3] == ["cmd", "time", "cmd"]
    assert steps[0].message == {"cmd": "owner", "name": "Ezequiel"}
    assert steps[-1].message["prompt"] == {"id": "req_9", "tool": "Bash", "hint": "npm test"}
    assert all(len(bp.encode(s.message)) < 4096 for s in steps + bp.after_decision_steps())
    assert "time" not in [next(iter(s.message)) for s in bp.scenario("x", "Bash", "ls", with_time=False)]


def test_decision_descriptions():
    assert "bug" in bp.describe_decision("once", destructive=True)
    assert "aprobado" in bp.describe_decision("once", destructive=False)
    assert "compu" in bp.describe_decision(None, destructive=True)
    assert buddy_sim.looks_destructive("rm -rf build") and not buddy_sim.looks_destructive("npm test")


def test_sim_explains_how_to_install_bleak_when_missing(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "bleak", None)  # import bleak -> ImportError
    assert buddy_sim.load_bleak() is None
    assert buddy_sim.main(["--scan"]) == 2
    err = capsys.readouterr().err
    assert "pip install bleak" in err and ".venv-ble" in err


def test_sim_help_works_without_bleak():
    proc = subprocess.run([sys.executable, str(BLE_DIR / "buddy_sim.py"), "--help"], capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    assert proc.returncode == 0
    assert "Claude Clawdin" in proc.stdout and "--hint" in proc.stdout


def test_sim_flags_for_write_without_response_and_bursts():
    args = buddy_sim.parse_args(["--no-response", "--burst", "3"])
    assert args.no_response and args.burst == 3
    default = buddy_sim.parse_args([])
    assert not default.no_response and default.burst == 0


def test_burst_turns_are_big_but_under_the_4kb_limit_and_not_end_of_turn():
    events = bp.burst_turns(3)
    assert len(events) == 3
    for event in events:
        size = len(bp.encode(event)) - 1
        assert bp.MAX_TURN_EVENT_BYTES - 200 < size <= bp.MAX_TURN_EVENT_BYTES
        assert event["role"] == "assistant"
        assert any(block["type"] == "tool_use" for block in event["content"])
    assert len({json.dumps(e) for e in events}) == 3
