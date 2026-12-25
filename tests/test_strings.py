"""Every key the code uses has words, and the words follow the house style."""
from __future__ import annotations

import json
import re
from pathlib import Path

COMP = Path(__file__).resolve().parent.parent / "custom_components" / "milwaukee_onekey"
STRINGS = json.loads((COMP / "strings.json").read_text())
SOURCE = "\n".join(p.read_text() for p in COMP.glob("*.py"))


def _walk(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, str):
        yield node


def test_strings_match_en() -> None:
    assert (COMP / "strings.json").read_text() == (COMP / "translations" / "en.json").read_text()


def test_exception_keys_have_words() -> None:
    used = set(re.findall(r'self\._error\(\s*"([a-z_]+)"', SOURCE))
    assert used
    assert used <= set(STRINGS["exceptions"])


def test_abort_and_progress_keys_have_words() -> None:
    aborts = set(re.findall(r'async_abort\(\s*reason="([a-z_]+)"', SOURCE))
    assert aborts <= set(STRINGS["config"]["abort"])
    progress = set(re.findall(r'progress_action="([a-z_]+)"', SOURCE))
    assert progress <= set(STRINGS["config"]["progress"])
    for step in re.findall(r'(?<!next_)step_id="([a-z_]+)"', SOURCE):
        assert step in STRINGS["config"]["step"] or step in ("searching", "init")


def test_plain_words() -> None:
    banned = ("GATT", "HCI", "BLE ", "—", "!", "NFC", "hex ")
    for text in _walk({k: v for k, v in STRINGS.items() if k != "entity"}):
        for word in banned:
            assert word not in text, (word, text)


def test_done_screens_have_card_variants() -> None:
    done = STRINGS["config"]["create_entry"]
    assert "Community" in done["ready"] and "By card" in done["ready"]
    assert "refresh the page first, then" not in done["ready"]
    assert "{dashboard}" in done["ready_card"]
    assert "{dashboard}" in done["ready_card_failed"]
    assert STRINGS["selector"]["add_card"]["options"]["not_now"] == "Not now"
    assert STRINGS["config"]["step"]["add_card"]["data_description"]["dashboard"]


def test_repair_issues_have_words() -> None:
    used = set(re.findall(r'async_create_issue\(.*?translation_key="([a-z_]+)"', SOURCE, re.S))
    assert used
    assert used == set(STRINGS["issues"])


def test_every_find_it_status_has_words() -> None:
    options = re.search(r"RING_STATUS_OPTIONS = \[(.*?)\]", SOURCE).group(1)
    states = STRINGS["entity"]["sensor"]["ring_status"]["state"]
    assert re.findall(r'"([a-z]+)"', options) == list(states)
