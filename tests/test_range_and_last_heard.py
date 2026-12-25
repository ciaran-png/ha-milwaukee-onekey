"""In Bluetooth Range and the last heard time around a start and a stop of Home Assistant."""
from __future__ import annotations

import datetime as dt
from unittest.mock import patch

import pytest

pytest.importorskip("homeassistant")

from homeassistant import config_entries  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402
from homeassistant.helpers.storage import Store  # noqa: E402
from homeassistant.util import dt as dt_util  # noqa: E402

from .conftest import TAG_ADDRESS, make_info  # noqa: E402

DOMAIN = "milwaukee_onekey"
COORD = f"custom_components.{DOMAIN}.coordinator"
ENTRY_ID = "01JTESTMILWAUKEERANGE00000"


async def _setup(hass, fake_bt, heard, options=None, **stored):
    fake_bt.heard = heard
    await Store(hass, 1, f"{DOMAIN}.{ENTRY_ID}").async_save(
        {"last_seen": dt_util.utcnow().isoformat(), "room": "Garage", **stored}
    )
    entry = config_entries.ConfigEntry(
        version=1, minor_version=1, domain=DOMAIN, title="ONE-KEY tag BBCC",
        data={"address": TAG_ADDRESS}, source="bluetooth", unique_id=TAG_ADDRESS,
        options=options or {}, discovery_keys={}, subentries_data=None, entry_id=ENTRY_ID,
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    return entry.runtime_data


def _in_range(hass):
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{TAG_ADDRESS}_in_range"
    )
    return hass.states.get(entity_id)


@pytest.mark.parametrize("cached_age", [None, 700])
async def test_in_range_is_unknown_until_the_away_time_has_passed(hass, fake_bt, cached_age) -> None:
    """No advert since start, or only one from long before it, says nothing yet."""
    heard = [] if cached_age is None else [make_info(age=cached_age)]
    coord = await _setup(hass, fake_bt, heard)
    assert _in_range(hass).state == "unknown"
    assert "last_heard" not in _in_range(hass).attributes
    coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
    assert _in_range(hass).state == "unknown"
    # Silent for the whole away time since start: now it is away.
    coord._started_mono -= 601
    coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
    assert _in_range(hass).state == "off"
    assert "last_heard" in _in_range(hass).attributes


async def test_a_tag_that_was_already_away_stays_away_after_a_start(hass, fake_bt) -> None:
    """No unknown first, and no second change to off when the away time has passed."""
    lost = (dt_util.utcnow() - dt.timedelta(days=3)).isoformat()
    coord = await _setup(hass, fake_bt, [], last_seen=lost, in_range=False)
    first = _in_range(hass)
    assert first.state == "off" and first.attributes["last_heard"] == lost
    coord._started_mono -= 601
    coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
    assert _in_range(hass).last_changed == first.last_changed


async def test_a_long_stop_does_not_make_an_in_range_tag_away(hass, fake_bt) -> None:
    """In range when Home Assistant stopped an hour ago: unknown, since nobody listened."""
    stopped = (dt_util.utcnow() - dt.timedelta(hours=1)).isoformat()
    await _setup(hass, fake_bt, [], last_seen=stopped, in_range=True)
    assert _in_range(hass).state == "unknown"


async def test_away_is_saved_when_home_assistant_stops(hass, fake_bt) -> None:
    coord = await _setup(hass, fake_bt, [make_info(age=1)])
    coord.state.in_range = False
    await hass.async_stop(force=True)
    stored = await Store(hass, 1, f"{DOMAIN}.{ENTRY_ID}").async_load()
    assert stored["in_range"] is False


async def test_first_advert_after_start_turns_in_range_on(hass, fake_bt) -> None:
    coord = await _setup(hass, fake_bt, [])
    coord._ingest_service_info(make_info(), from_cache=False)
    assert _in_range(hass).state == "on"


async def test_in_range_ends_when_the_advert_is_older_than_the_host(hass, fake_bt) -> None:
    """Host up for 100 s, tag heard by a proxy 170 s ago, away time above Home Assistant's cache."""
    coord = await _setup(hass, fake_bt, [], {"presence_timeout": 1800})
    info = make_info(age=170)
    with patch(f"{COORD}.time.monotonic", return_value=100.0):
        coord._ingest_service_info(info, from_cache=True)
    assert _in_range(hass).state == "on"
    # Home Assistant has dropped the advert, and the tag was not heard again.
    with patch(f"{COORD}.time.monotonic", return_value=100.0 + 1800):
        coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
    assert _in_range(hass).state == "off"


async def test_last_heard_time_is_saved_when_home_assistant_stops(hass, fake_bt) -> None:
    coord = await _setup(hass, fake_bt, [make_info(age=1)])
    await coord._store.async_save(coord.state.to_store())  # nothing left to save
    coord.state.last_seen += dt.timedelta(days=10)  # heard since, same battery and room
    heard = coord.state.last_seen
    await hass.async_stop(force=True)
    stored = await Store(hass, 1, f"{DOMAIN}.{ENTRY_ID}").async_load()
    assert stored["last_seen"] == heard.isoformat()


async def test_a_change_of_in_range_is_saved_without_a_stop(hass, fake_bt) -> None:
    """Back after being away, then away again. A power cut leaves only what was saved."""
    coord = await _setup(hass, fake_bt, [], in_range=False)
    info = make_info(age=1)
    coord._ingest_service_info(info, from_cache=False)  # brings the battery level too
    with patch.object(coord, "_schedule_store_save") as save:
        coord._ingest_service_info(info, from_cache=False)
        save.assert_not_called()
        coord._last_adv_mono -= 601
        coord._async_refresh_cache_and_timeouts(dt_util.utcnow())
        assert coord.state.in_range is False
        save.assert_called_once()
        coord._ingest_service_info(info, from_cache=False)
        assert coord.state.in_range is True
        assert save.call_count == 2
