"""Tests de la memoria de Clawdin dentro del código real de xiaozhi-server.

Usa el cargador ``core.utils.memory.create_instance``, la clase base real y el
puente copiado a ``core/providers/memory/clawdin_memory/clawdin_memory.py``, y
el reemplazo de ``<memory>`` de ``core/utils/dialogue.py``.
"""

import asyncio
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import SERVER_DIR, copy_server_tree, have_xiaozhi, xiaozhi_modules  # noqa: E402
from test_memory_notes import FakeLLM, Msg  # noqa: E402

BRIDGE = SERVER_DIR / "clawdin" / "memory" / "server_plugin" / "clawdin_memory.py"

pytestmark = pytest.mark.skipif(not have_xiaozhi(), reason="no está el código de xiaozhi-server en third_party")


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    root = copy_server_tree(tmp_path / "xiaozhi-server")
    target = root / "core" / "providers" / "memory" / "clawdin_memory" / "clawdin_memory.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BRIDGE, target)
    monkeypatch.chdir(root)  # create_instance busca core/providers/memory/<type>/<type>.py relativo al cwd
    logs = []
    with xiaozhi_modules(root, log_sink=logs):
        yield root, logs


def make(**extra):
    from core.utils import memory as loader

    config = {"type": "clawdin_memory", "path": "data/clawdin_memoria.txt"}
    config.update(extra)
    return loader.create_instance("clawdin_memory", config, None)


CHARLA = [Msg("system", "persona"), Msg("user", "Hola Clawdin, soy Eze"), Msg("assistant", "🙂 ¡Eze!")]


def test_loader_finds_the_bridge_and_builds_our_provider(tree):
    root, logs = tree
    from core.providers.memory.base import MemoryProviderBase
    from clawdin.memory.provider import ClawdinMemoryProvider

    provider = make()
    assert isinstance(provider, ClawdinMemoryProvider) and isinstance(provider, MemoryProviderBase)
    assert sys.modules["core.providers.memory.clawdin_memory.clawdin_memory"].__file__.startswith(str(root))
    assert any("Memoria de Clawdin" in message for _, message in logs)


def test_save_then_query_across_connections(tree):
    root, _ = tree
    provider = make()
    llm = FakeLLM("- Se llama Eze.")
    provider.init_memory("02:00:00:c1:a7:d1", llm, summary_memory=None, save_to_file=True)
    assert asyncio.run(provider.query_memory("hola")) == ""
    assert asyncio.run(provider.save_memory(CHARLA, "sesion-1")) == "- Se llama Eze."
    assert (root / "data" / "clawdin_memoria.txt").read_text(encoding="utf-8") == "- Se llama Eze.\n"

    # Otra charla, desde otro aparato (la placa): la misma memoria.
    provider.init_memory("aa:bb:cc:dd:ee:ff", FakeLLM(), summary_memory=None, save_to_file=True)
    assert asyncio.run(provider.query_memory("¿te acordás?")) == "- Se llama Eze."

    # Y sobrevive a un reinicio del server.
    assert asyncio.run(make().query_memory("x")) == "- Se llama Eze."


def test_a_chat_without_the_human_does_not_call_the_llm(tree):
    provider = make()
    llm = FakeLLM()
    provider.init_memory("dev", llm)
    assert asyncio.run(provider.save_memory([Msg("system", "persona")], "s")) is None
    assert llm.calls == []


def test_llm_errors_keep_the_old_memory_and_do_not_raise(tree):
    root, logs = tree
    (root / "data").mkdir(exist_ok=True)
    (root / "data" / "clawdin_memoria.txt").write_text("- Toma mate.\n", encoding="utf-8")
    provider = make()
    provider.init_memory("dev", FakeLLM(error=RuntimeError("sin red")))
    assert asyncio.run(provider.save_memory(CHARLA, "s")) is None
    assert asyncio.run(provider.query_memory("x")) == "- Toma mate."
    assert any(level == "error" and "no pude resumir" in message for level, message in logs)

    provider.init_memory("dev", FakeLLM("  "))
    assert asyncio.run(provider.save_memory(CHARLA, "s")) == "- Toma mate."
    assert (root / "data" / "clawdin_memoria.txt").read_text(encoding="utf-8") == "- Toma mate.\n"


def test_memory_lands_inside_the_memory_tag_of_our_template(tree):
    from core.utils.dialogue import Dialogue, Message
    from clawdin.llm.persona import load_template

    dialogue = Dialogue()
    dialogue.put(Message(role="system", content=load_template()))
    dialogue.put(Message(role="user", content="hola"))
    system = dialogue.get_llm_dialogue_with_memory("- Se llama Eze.")[0]["content"]
    assert "<memory>\n- Se llama Eze.\n</memory>" in system
    assert system.index("<memoria>") < system.index("<memory>")
