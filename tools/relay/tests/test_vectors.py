"""Los vectores compartidos con el firmware: el detector de comandos destructivos
(destructive_vectors.json, lo corre también fw-host) y el protocolo
(relay_vectors.json, lo corre también fw-host con el C++ del aparato)."""

from __future__ import annotations

import json
import re

import pytest

import destructive_command as dc
import relay_protocol as rp
from conftest import REPO

DESTRUCTIVE = json.loads((REPO / "firmware/clawdin/tests/destructive_vectors.json").read_text(encoding="utf-8"))
RELAY = json.loads((REPO / "firmware/clawdin/tests/relay_vectors.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("command", DESTRUCTIVE["destructive"])
def test_destructive(command):
    assert dc.is_destructive_command(command), command


@pytest.mark.parametrize("command", DESTRUCTIVE["safe"])
def test_safe(command):
    assert not dc.is_destructive_command(command), command


@pytest.mark.parametrize("case", DESTRUCTIVE["prompts"], ids=lambda c: f"{c['tool']}|{c['hint']}")
def test_prompt_needs_pc(case):
    assert dc.prompt_needs_pc(case["tool"], case["hint"]) == case["needs_pc"]


def test_vectors_include_every_case_of_the_cpp_test():
    """test_destructive.cc tiene su propia lista: todos sus casos tienen que estar en los vectores."""
    src = (REPO / "firmware/clawdin/tests/test_destructive.cc").read_text(encoding="utf-8")
    literals = []
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith(("//", "#")) or "CHECK" in line or "Fail(" in line:
            continue
        for match in re.finditer(r'"((?:[^"\\]|\\.)*)"', line):
            literals.append(match.group(1).encode("latin-1", "backslashreplace").decode("unicode_escape")
                            .encode("latin-1").decode("utf-8"))
    vectors = set(DESTRUCTIVE["destructive"]) | set(DESTRUCTIVE["safe"])
    missing = [c for c in literals if c not in vectors]
    assert len(literals) >= 100
    assert not missing, missing


def test_null_bytes_are_checked_on_both_sides():
    assert dc.is_destructive_command("echo hola\0rm -rf /")
    assert not dc.is_destructive_command(None)
    assert not dc.is_destructive_command("")


def test_relay_vectors_are_up_to_date():
    import relay_vectors_gen
    current = (REPO / "firmware/clawdin/tests/relay_vectors.json").read_text(encoding="utf-8")
    assert current == relay_vectors_gen.render(), "corré tools/relay/tests/relay_vectors_gen.py"


def test_relay_vectors_in_order_with_one_verifier():
    key = bytes.fromhex(RELAY["key_hex"])
    verifier = rp.Verifier(key, RELAY["device_id"])
    codes = set()
    for case in RELAY["cases"]:
        payload = bytes.fromhex(case["payload_hex"])
        try:
            data = verifier.verify(case["topic"], payload, RELAY["now"])
            got = "ok"
        except rp.RelayError as exc:
            got = exc.code
        codes.add(got)
        assert got == case["expect"], case["name"]
        if got == "ok":
            assert rp.canonical(case["topic"], data).hex() == case["canonical_hex"], case["name"]
            assert rp.sign(key, case["topic"], data) == case["sig"], case["name"]
    assert codes == {"ok", "too_big", "json", "version", "field", "topic", "sig", "old", "replay"}
