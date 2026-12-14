"""Setting the entry up, tearing it down, and what happens in between.

The failure that matters most here is not a crash. It is a setup that fails *after* the client
has a socket: Home Assistant does not call `async_unload_entry` for a setup that raised, and it
retries on a backoff, so every attempt would leak a session to a unit that has a finite number
of them. `test_a_failed_setup_closes_the_client` and `test_a_cancelled_setup_stops_the_client` are
what keep that closed.
"""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from custom_components.ha_monolith_htp1 import async_setup_entry, async_unload_entry
from custom_components.ha_monolith_htp1.const import DOMAIN
from custom_components.ha_monolith_htp1.htp1.client import Htp1ConnectionError

PATCH_CLIENT = "custom_components.ha_monolith_htp1.Htp1Client"


async def _stop_like_the_client() -> None:
    """The real client's stop, as its caller sees it.

    Since #20 it tears down, then raises a cancellation of its caller rather than returning.
    """
    task = asyncio.current_task()
    if task is not None and task.cancelling() > 0:
        raise asyncio.CancelledError


async def _wait_until_cancelled(started: asyncio.Event) -> None:
    started.set()
    await asyncio.Event().wait()


async def _setup(hass, entry, client):
    with patch(PATCH_CLIENT, return_value=client):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


def _device(hass, entry):
    """The processor's device, by its serial, as the entry registered it.

    Not `async_get_device(identifiers=...)`: Home Assistant deprecates it, since identifiers are
    no longer unique across config entries, and it raises when a test calls it.
    """
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, "TESTSN0001"), entry.entry_id)


async def _assert_the_coordinator_is_shut_down(coordinator, mock_client) -> None:
    """What the parent's shutdown does: from then on, the coordinator ignores a refresh."""
    mock_client.async_refresh.reset_mock()
    await coordinator.async_refresh()
    mock_client.async_refresh.assert_not_awaited()


async def test_setup_creates_the_entry_and_device(hass, config_entry, mock_client):
    """AC-30, AC-35."""
    await _setup(hass, config_entry, mock_client)

    assert config_entry.state is ConfigEntryState.LOADED
    device = _device(hass, config_entry)
    assert device is not None
    # One device for the entry: every entity attaches to the one setup registered.
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), config_entry.entry_id)
    assert [d.id for d in devices] == [device.id]
    assert device.manufacturer == "Monoprice"
    assert device.model == "Monolith HTP-1"
    assert device.serial_number == "TESTSN0001"
    assert device.sw_version == "V2.1.1"
    # The unit serves its own web UI, and a link to it is more useful than none.
    assert device.configuration_url == "http://10.0.0.1/"


async def test_the_device_is_named_from_the_unit(hass, config_entry, mock_client):
    """The integration this replaces created no device at all, so nothing had a name."""
    await _setup(hass, config_entry, mock_client)
    device = _device(hass, config_entry)
    assert device.name == "Test Processor"


async def test_runtime_data_is_used(hass, config_entry, mock_client):
    """AC-34. `hass.data[DOMAIN][entry_id]` is the pattern this replaced."""
    await _setup(hass, config_entry, mock_client)
    assert config_entry.runtime_data.client is mock_client
    assert config_entry.runtime_data.coordinator is not None
    assert DOMAIN not in hass.data or config_entry.entry_id not in hass.data.get(DOMAIN, {})


async def test_an_unreachable_unit_defers_setup(hass, config_entry, mock_client):
    """AC-31. Home Assistant retries a ConfigEntryNotReady; it does not retry a hard failure."""
    mock_client.async_start.side_effect = Htp1ConnectionError("unreachable")

    await _setup(hass, config_entry, mock_client)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_a_failed_setup_closes_the_client(hass, config_entry, mock_client):
    """AC-32. Every retry would otherwise leak a socket to a unit with a finite number."""
    with patch(
        "custom_components.ha_monolith_htp1.Htp1Coordinator", side_effect=RuntimeError("boom")
    ):
        await _setup(hass, config_entry, mock_client)

    assert config_entry.state is not ConfigEntryState.LOADED
    mock_client.async_stop.assert_awaited()


@pytest.mark.parametrize(
    "stop",
    [
        pytest.param(None, id="the stop returns"),
        pytest.param(_stop_like_the_client, id="the stop hands the cancellation on"),
    ],
)
async def test_a_cancelled_setup_stops_the_client(hass, config_entry, mock_client, stop):
    """AC-50, issue #21. A setup cancelled during the platform forward stops the client.

    `CancelledError` is not an `Exception`, so a handler for errors alone left the socket open
    and the supervisor running. The setup still ends cancelled, whether the stop returns or
    raises the cancellation itself, as the real client's does.

    Called directly, not through `hass.config_entries.async_setup`. After a setup that didn't
    succeed, Home Assistant runs the entry's on-unload callbacks, and the coordinator registers
    its own shutdown there, which stops the client later and would hide the gap in this handler.
    """
    mock_client.async_stop.side_effect = stop
    forwarding = asyncio.Event()

    async def forward_until_cancelled(*_args) -> None:
        await _wait_until_cancelled(forwarding)

    with (
        patch(PATCH_CLIENT, return_value=mock_client),
        patch.object(hass.config_entries, "async_forward_entry_setups", forward_until_cancelled),
    ):
        setup = asyncio.create_task(async_setup_entry(hass, config_entry))
        await forwarding.wait()
        setup.cancel()
        with pytest.raises(asyncio.CancelledError):
            await setup

    assert setup.cancelled() is True
    mock_client.async_stop.assert_awaited_once()


async def test_unload_stops_the_client(hass, config_entry, mock_client):
    """AC-33."""
    await _setup(hass, config_entry, mock_client)

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.NOT_LOADED
    mock_client.async_stop.assert_awaited()


@pytest.mark.parametrize(
    "stop",
    [
        pytest.param(None, id="the stop returns"),
        pytest.param(_stop_like_the_client, id="the stop hands the cancellation on"),
    ],
)
async def test_a_cancelled_unload_stops_the_client(hass, config_entry, mock_client, stop):
    """AC-52, issue #25. An unload cancelled during the platform unload stops the client.

    Home Assistant cancels an unload that runs too long, and it runs the entry's on-unload
    callbacks, where the coordinator registers its own shutdown, only after an unload that
    returned. So nothing else stops the client: it kept its socket and its supervisor until
    the next setup or a restart. The unload still ends cancelled, whether the stop returns or
    raises the cancellation itself, as the real client's does.

    Called directly, like the cancelled setup's test, so the task this cancels is the unload
    itself, and the cancellation can be seen to come out of it.
    """
    await _setup(hass, config_entry, mock_client)
    coordinator = config_entry.runtime_data.coordinator
    mock_client.async_stop.side_effect = stop
    unloading = asyncio.Event()

    async def unload_until_cancelled(*_args) -> bool:
        await _wait_until_cancelled(unloading)
        return True

    with patch.object(hass.config_entries, "async_unload_platforms", unload_until_cancelled):
        unload = asyncio.create_task(async_unload_entry(hass, config_entry))
        await unloading.wait()
        unload.cancel()
        with pytest.raises(asyncio.CancelledError):
            await unload

    assert unload.cancelled() is True
    mock_client.async_stop.assert_awaited_once()
    mock_client.async_stop.side_effect = None
    await _assert_the_coordinator_is_shut_down(coordinator, mock_client)


async def test_a_failed_unload_stops_the_client(hass, config_entry, mock_client):
    """AC-52, issue #25. An unload whose platform unload raises stops the client too.

    Home Assistant logs the error and marks the entry as failed to unload, without running its
    on-unload callbacks, so this was the same leak as a cancelled unload. The error comes out
    of the unload unchanged.
    """
    await _setup(hass, config_entry, mock_client)
    coordinator = config_entry.runtime_data.coordinator

    with (
        patch.object(
            hass.config_entries,
            "async_unload_platforms",
            AsyncMock(side_effect=RuntimeError("boom")),
        ),
        pytest.raises(RuntimeError, match="boom"),
    ):
        await async_unload_entry(hass, config_entry)

    mock_client.async_stop.assert_awaited_once()
    await _assert_the_coordinator_is_shut_down(coordinator, mock_client)


async def test_a_cancelled_stop_still_shuts_the_coordinator_down(hass, config_entry, mock_client):
    """AC-51, issue #21. A cancelled stop still runs the coordinator's own shutdown.

    Since #20 the client's stop passes a cancellation of its caller on, after its teardown. The
    coordinator awaited it before `DataUpdateCoordinator.async_shutdown`, so a cancelled stop
    skipped that, and the coordinator went on taking refreshes. The shutdown still ends
    cancelled.
    """
    await _setup(hass, config_entry, mock_client)
    coordinator = config_entry.runtime_data.coordinator
    stopping = asyncio.Event()

    async def stop_until_cancelled() -> None:
        await _wait_until_cancelled(stopping)

    mock_client.async_stop.side_effect = stop_until_cancelled
    shutdown = asyncio.create_task(coordinator.async_shutdown())
    await stopping.wait()
    shutdown.cancel()
    with pytest.raises(asyncio.CancelledError):
        await shutdown
    mock_client.async_stop.side_effect = None

    assert shutdown.cancelled() is True
    await _assert_the_coordinator_is_shut_down(coordinator, mock_client)


async def test_the_coordinator_does_not_poll(hass, config_entry, mock_client):
    """AC-36. An idle connection sent zero bytes over ninety seconds; polling is pure waste."""
    await _setup(hass, config_entry, mock_client)
    assert config_entry.runtime_data.coordinator.update_interval is None


async def test_a_push_updates_the_coordinator(hass, config_entry, mock_client):
    """AC-37. Nothing is requested; the unit simply says what changed."""
    await _setup(hass, config_entry, mock_client)
    coordinator = config_entry.runtime_data.coordinator

    mock_client.mirror.apply_ops([{"op": "replace", "path": "/volume", "value": -31}])
    for listener in mock_client.listeners:
        listener(frozenset({"volume"}))
    await hass.async_block_till_done()

    assert coordinator.last_update_success is True
    assert coordinator.mirror.get("volume") == -31


async def test_entities_go_unavailable_and_recover(hass, config_entry, mock_client, caplog):
    """AC-38, AC-39. One line per outage, one on recovery — not one per retry."""
    await _setup(hass, config_entry, mock_client)
    coordinator = config_entry.runtime_data.coordinator

    with caplog.at_level(logging.INFO):
        mock_client.connected = False
        for _ in range(6):  # six failed reconnects across the ladder
            for listener in mock_client.listeners:
                listener(frozenset())
        await hass.async_block_till_done()
        assert coordinator.last_update_success is False

        mock_client.connected = True
        for listener in mock_client.listeners:
            listener(frozenset({"volume"}))
        await hass.async_block_till_done()

    assert coordinator.last_update_success is True
    reconnected = [r for r in caplog.records if "Reconnected" in r.getMessage()]
    assert len(reconnected) == 1, "recovery must be logged exactly once"


async def test_an_outage_logs_once_and_recovery_logs_once(hass, config_entry, mock_client, caplog):
    """AC-39. Six failed reconnects are one outage: one line for it, one when it ends.

    The outage line is Home Assistant's, from `async_set_update_error`, which logs only when the
    last update succeeded; the recovery line is the coordinator's own. Both name the unit.
    """
    await _setup(hass, config_entry, mock_client)

    with caplog.at_level(logging.INFO):
        mock_client.connected = False
        for _ in range(6):  # six failed reconnects across the ladder
            for listener in mock_client.listeners:
                listener(frozenset())
        await hass.async_block_till_done()

        mock_client.connected = True
        for listener in mock_client.listeners:
            listener(frozenset({"volume"}))
        await hass.async_block_till_done()

    messages = [record.getMessage() for record in caplog.records]
    outage = [m for m in messages if "lost the connection to 10.0.0.1" in m]
    recovery = [m for m in messages if "Reconnected to 10.0.0.1" in m]
    assert len(outage) == 1, f"the outage must be logged exactly once: {outage}"
    assert len(recovery) == 1, f"recovery must be logged exactly once: {recovery}"


async def test_changing_options_does_not_reload_the_entry(hass, config_entry, mock_client):
    """AC-48. Reloading would drop a healthy socket and blank every entity to set a number."""
    await _setup(hass, config_entry, mock_client)
    client_before = config_entry.runtime_data.client

    hass.config_entries.async_update_entry(config_entry, options={"max_volume_db": -20})
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.runtime_data.client is client_before, "the entry was reloaded"
    mock_client.async_stop.assert_not_awaited()


@pytest.mark.parametrize(
    ("fraction", "expected"),
    [(1.0, 0), (0.0, -50), (0.5, -25)],
)
async def test_volume_is_written_in_device_units(
    hass, config_entry, mock_client, fraction, expected
):
    """The unit takes integer dB over its own range, not a percentage."""
    await _setup(hass, config_entry, mock_client)
    await config_entry.runtime_data.coordinator.async_set_volume_fraction(fraction)
    mock_client.async_write.assert_awaited_with("/volume", expected)


async def test_the_volume_ceiling_limits_what_is_sent(hass, config_entry, mock_client):
    """The reported level still comes from the unit's real range; only writes are clamped."""
    hass.config_entries.async_update_entry(config_entry, options={"max_volume_db": -20})
    await _setup(hass, config_entry, mock_client)

    await config_entry.runtime_data.coordinator.async_set_volume_fraction(1.0)

    mock_client.async_write.assert_awaited_with("/volume", -20)


@pytest.mark.parametrize(
    ("fraction", "expected"),
    [(0.0, -50), (0.5, -25), (0.6, -20), (0.9, -20)],
)
async def test_the_volume_limit_only_cuts_off_the_top(
    hass, config_entry, mock_client, fraction, expected
):
    """AC-49, issue #18. 0..1 is the unit's whole range, -50..0 here, limit or no limit.

    So 50 % is -25 dB, as on the unit's display, and a level above the -20 limit sends -20.
    Spreading 0..1 over -50..-20 instead sent -35 for 50 %, which then read back as 30 %.
    """
    hass.config_entries.async_update_entry(config_entry, options={"max_volume_db": -20})
    await _setup(hass, config_entry, mock_client)

    await config_entry.runtime_data.coordinator.async_set_volume_fraction(fraction)

    mock_client.async_write.assert_awaited_with("/volume", expected)


async def test_a_volume_limit_below_the_bottom_refuses_a_set(hass, config_entry, mock_client):
    """AC-49. No level is both under the limit and inside the unit's range.

    So the set is refused visibly, rather than landing on the unit's minimum, above the limit.
    """
    hass.config_entries.async_update_entry(config_entry, options={"max_volume_db": -60})
    await _setup(hass, config_entry, mock_client)

    with pytest.raises(HomeAssistantError):
        await config_entry.runtime_data.coordinator.async_set_volume_fraction(0.5)

    mock_client.async_write.assert_not_awaited()


async def test_turning_off_sleeps_by_default(hass, config_entry, mock_client):
    """Sleep, never shutdown.

    Shutdown takes the network with it — measured on 2026-08-16, the unit was silent for four
    minutes and needed its front panel. Mapping `turn_off` to that would mean Home Assistant
    lost the device every time somebody turned a room off, with no way to turn it back on.
    """
    await _setup(hass, config_entry, mock_client)

    await config_entry.runtime_data.coordinator.async_set_power(False)

    mock_client.async_write.assert_awaited_with("/powerAction", "sleep")


async def test_turning_off_can_be_configured_to_shut_down(hass, config_entry, mock_client):
    """Available, but only because someone chose it explicitly in the options."""
    hass.config_entries.async_update_entry(config_entry, options={"power_off_action": "off"})
    await _setup(hass, config_entry, mock_client)

    await config_entry.runtime_data.coordinator.async_set_power(False)

    mock_client.async_write.assert_awaited_with("/powerAction", "off")


async def test_do_nothing_really_does_nothing(hass, config_entry, mock_client):
    """A stray automation must not be able to silence a room that opted out."""
    hass.config_entries.async_update_entry(config_entry, options={"power_off_action": "do_nothing"})
    await _setup(hass, config_entry, mock_client)
    mock_client.async_write.reset_mock()

    await config_entry.runtime_data.coordinator.async_set_power(False)

    mock_client.async_write.assert_not_awaited()
