"""Find it says what is known: connecting, ring sent, ring accepted or refused."""
from __future__ import annotations

import json
import struct
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("homeassistant")

from homeassistant.exceptions import HomeAssistantError  # noqa: E402

from .test_motion import COORD, FakeTag, _connect, _entity, _setup  # noqa: E402

COMP = Path(__file__).resolve().parent.parent / "custom_components" / "milwaukee_onekey"
CARD = (COMP / "frontend" / "milwaukee-tag-card.js").read_text()
WORDS = json.loads((COMP / "strings.json").read_text())["entity"]["sensor"]["ring_status"]["state"]


async def test_status_is_ringing_only_once_the_command_is_sent(hass, fake_bt) -> None:
    entry = await _setup(hass, fake_bt)
    tag = FakeTag(drop_every_second=False)
    seen: list[tuple[str, int]] = []

    def _note() -> None:
        seen.append((hass.states.get(_entity(hass, "sensor", "ring_status")).state, tag.sent))

    async def _slow_connect(*_a, **_k):
        _note()
        return tag

    a, b = _connect(tag)
    with a, b, patch(f"{COORD}.establish_connection", _slow_connect):
        unsub = entry.runtime_data.async_add_listener(_note)
        await entry.runtime_data.async_ring_tag(1)
        unsub()
    assert ("connecting", 0) in seen and ("ringing", 1) in seen
    assert not [s for s in seen if s[0] in ("ringing", "rang") and s[1] == 0]
    assert entry.runtime_data.ring_status == "rang"
    # The tag's answer says the command was accepted, not that a sound was heard.
    assert (WORDS["connecting"], WORDS["ringing"], WORDS["rang"]) == (
        "Connecting", "Ringing", "Ring accepted",
    )


@pytest.mark.parametrize(("code", "key"), [(0x1005, "ring_refused"), (0x1006, "speaker_busy")])
async def test_a_tag_that_answers_with_an_error_was_reached(hass, fake_bt, code, key) -> None:
    entry = await _setup(hass, fake_bt)
    tag = FakeTag()

    async def _refuse(_uuid, data, response=False):
        tag._reply(0x83, data[1], struct.pack(">H", code))

    tag.write_gatt_char = _refuse
    a, b = _connect(tag)
    with a, b, pytest.raises(HomeAssistantError) as err:
        await entry.runtime_data.async_ring_tag(1)
    assert err.value.translation_key == key
    assert entry.runtime_data.ring_status == "failed"


def test_card_words() -> None:
    assert "The tag rang." not in CARD
    assert "The tag accepted the ring." in CARD
    assert "Ringing the tag now." not in CARD
    assert '["waiting", "connecting", "ringing"].includes(rs)' in CARD
