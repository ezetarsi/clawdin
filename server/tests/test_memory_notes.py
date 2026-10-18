"""Tests de la memoria de Clawdin sin el server (notes.py)."""

import json
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clawdin.memory import notes  # noqa: E402

AR = timezone(timedelta(hours=-3))
NOW = datetime(2026, 10, 18, 15, 30, tzinfo=AR)


class Msg:
    def __init__(self, role, content):
        self.role = role
        self.content = content


class FakeLLM:
    def __init__(self, answer="- Se llama Eze.", error=None):
        self.answer = answer
        self.error = error
        self.calls = []

    def response_no_stream(self, system_prompt, user_prompt, **kwargs):
        self.calls.append((system_prompt, user_prompt, kwargs))
        if self.error:
            raise self.error
        return self.answer


def test_dialogue_lines_keep_only_what_was_said():
    msgs = [
        Msg("system", "<clawdin_persona>..."),
        Msg("user", "Hola Clawdin, me llamo Eze"),
        Msg("assistant", "🙂 ¡Eze! ¿Cómo venís?"),
        Msg("assistant", None),  # llamada a herramienta
        Msg("tool", '{"ok": true}'),
        {"role": "user", "content": json.dumps({"speaker": "Eze", "content": "Bien, con el mate"})},
        Msg("assistant", "¡Qué lindo!"),
    ]
    assert notes.dialogue_lines(msgs) == [
        "Humano: Hola Clawdin, me llamo Eze",
        "Clawdin: ¡Eze! ¿Cómo venís?",
        "Humano: Bien, con el mate",
        "Clawdin: ¡Qué lindo!",
    ]


def test_without_the_human_speaking_there_is_nothing_to_remember():
    assert not notes.human_spoke(notes.dialogue_lines([Msg("system", "x"), Msg("assistant", "🙂 Hola")]))
    assert notes.human_spoke(["Humano: hola"])


def test_summary_prompt_has_the_date_the_old_memory_and_the_chat():
    prompt = notes.build_summary_prompt("- Se llama Eze.", ["Humano: mañana rindo", "Clawdin: ¡Éxitos!"], NOW)
    assert "Hoy es 18 de octubre de 2026 (domingo)." in prompt
    assert "<memoria_anterior>\n- Se llama Eze.\n</memoria_anterior>" in prompt
    assert "Humano: mañana rindo\nClawdin: ¡Éxitos!" in prompt
    assert "(todavía nada)" in notes.build_summary_prompt("", ["Humano: hola"], NOW)


def test_summary_system_asks_for_absolute_dates_and_no_inventions():
    system = notes.SUMMARY_SYSTEM.format(max_chars=2000)
    assert "fechas absolutas" in system and "No inventes" in system and "2000" in system


def test_clean_notes_drops_code_fences_and_cuts_on_a_whole_line():
    assert notes.clean_notes("```\n- uno\n- dos\n```") == "- uno\n- dos"
    long = "\n".join(f"- nota {i:02d} con algo de texto" for i in range(100))
    cut = notes.clean_notes(long, max_chars=100)
    assert len(cut) <= 100 and cut.endswith("texto") and cut.count("\n") == len(cut.splitlines()) - 1


def test_notes_file_round_trip_keeps_the_previous_version(tmp_path):
    f = notes.NotesFile(tmp_path / "data" / "memoria.txt")
    assert f.read() == ""
    f.write("- Se llama Eze.")
    assert f.read() == "- Se llama Eze."
    f.write("- Se llama Eze.\n- Toma mate amargo.")
    assert f.read() == "- Se llama Eze.\n- Toma mate amargo."
    assert (tmp_path / "data" / "memoria.txt.anterior").read_text(encoding="utf-8").strip() == "- Se llama Eze."
    assert not (tmp_path / "data" / "memoria.txt.tmp").exists()


def test_notes_file_sees_changes_made_by_hand(tmp_path):
    path = tmp_path / "memoria.txt"
    f = notes.NotesFile(path)
    f.write("- uno")
    path.write_text("- editado a mano\n", encoding="utf-8")
    import os

    os.utime(path, (1, 1))  # otro mtime aunque el sistema de archivos sea lento
    assert f.read() == "- editado a mano"


def test_notes_file_is_safe_across_threads(tmp_path):
    f = notes.NotesFile(tmp_path / "m.txt")
    threads = [threading.Thread(target=f.write, args=(f"- nota {i}",)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert f.read().startswith("- nota ")


def test_summarize_calls_the_llm_without_persona_and_cleans_the_answer():
    llm = FakeLLM("```\n- Se llama Eze.\n- El 19 de octubre de 2026 rinde un final.\n```")
    result = notes.summarize(llm, "", ["Humano: soy Eze y mañana rindo"], NOW)
    assert result == "- Se llama Eze.\n- El 19 de octubre de 2026 rinde un final."
    system, user, kwargs = llm.calls[0]
    assert system.startswith("Sos la memoria de Clawdin")
    assert "Humano: soy Eze y mañana rindo" in user
    assert kwargs["max_tokens"] == notes.SUMMARY_MAX_TOKENS


def test_summarize_with_an_empty_answer_returns_empty():
    assert notes.summarize(FakeLLM("   "), "- algo", ["Humano: hola"], NOW) == ""
