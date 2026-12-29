"""Test results from earlier years, which can appear at any time when the practice allows access to them."""
from __future__ import annotations

from unittest.mock import patch

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nhs_records import coordinator
from custom_components.nhs_records.const import DOMAIN

from tests.standin import StandInClient
from tests.test_setup import DATA, _patch_all, _setup

RESULTS = "sensor.nhs_sam_test_results"


def _result(uid: str, day: str) -> dict:
    return {"id": uid, "date": {"value": f"{day}T09:00:00+00:00"}, "description": f"Test {uid}"}


def _entry() -> MockConfigEntry:
    return MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")


def _with_record(client: StandInClient, results: list[dict], first_entry: str) -> None:
    async def record():
        return {"testResults": {"data": results}, "tppDcrEvents": {"data": [{"date": first_entry, "eventItems": []}]}}

    client.record = record


async def test_older_results_join_the_recent_ones_once_each_newest_first(hass):
    client, entry, year = StandInClient(), _entry(), dt_util.now().year
    recent = _result("new", f"{year}-01-02")
    _with_record(client, [recent], f"{year}-01-01")
    client.results = {year: [recent], 2004: [_result("old", "2004-05-06")]}
    with _patch_all(client):
        await _setup(hass, entry)
        state = hass.states.get(RESULTS)
        assert state.state == "2" and [r["id"] for r in state.attributes["items"]] == ["new", "old"]
        assert state.attributes["items"][1]["detail"] == "Detail of old"
        assert min(client.years_asked) == coordinator.FIRST_RESULTS_YEAR
        # Later refreshes only look at recent years, and keep what was found.
        client.years_asked.clear()
        await entry.runtime_data.async_refresh()
        assert min(client.years_asked) == year - coordinator.RECENT_RESULT_YEARS
        assert hass.states.get(RESULTS).state == "2" and client.details_asked == ["new", "old"]


async def test_every_year_is_checked_again_when_the_record_reaches_further_back(hass):
    client, entry, year = StandInClient(), _entry(), dt_util.now().year
    _with_record(client, [], f"{year}-01-01")
    with _patch_all(client):
        await _setup(hass, entry)
        assert hass.states.get(RESULTS).state == "0"
        client.years_asked.clear()
        client.results = {1999: [_result("old", "1999-05-06")]}
        _with_record(client, [], "1998-01-01")  # the practice has just allowed the full history
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(RESULTS).state == "1"


async def test_every_year_is_checked_again_after_a_week(hass):
    client, entry = StandInClient(), _entry()
    with _patch_all(client):
        await _setup(hass, entry)
        client.years_asked.clear()
        entry.runtime_data._older["checked"] = "2020-01-01T00:00:00+00:00"
        await entry.runtime_data.async_refresh()
        assert min(client.years_asked) == coordinator.FIRST_RESULTS_YEAR


async def test_saved_results_survive_a_restart_a_refusal_and_a_failure(hass):
    client, entry = StandInClient(), _entry()
    client.results = {dt_util.now().year - 1: [_result("old", "2004-05-06")]}
    with _patch_all(client):
        await _setup(hass, entry)
        client.results, client.results_access = {}, False
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(RESULTS).state == "1"

        async def broken(_year):
            raise coordinator.NhsError("down")

        client.results_for_year = broken
        await entry.runtime_data.async_refresh()
        assert entry.runtime_data.last_update_success and hass.states.get(RESULTS).state == "1"


async def test_a_long_history_is_read_in_stages_newest_first(hass):
    client, entry = StandInClient(), _entry()
    client.results = {2004: [_result(str(n), f"2004-05-{n:02}") for n in range(1, 6)]}
    with _patch_all(client), patch.object(coordinator, "MAX_RESULT_DETAILS", 3):
        await _setup(hass, entry)
        assert client.details_asked == ["5", "4", "3"] and hass.states.get(RESULTS).state == "5"
        await entry.runtime_data.async_refresh()
        assert client.details_asked == ["5", "4", "3", "2", "1"]
