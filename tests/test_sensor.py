from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nhs_records.api import NhsAuthExpired
from custom_components.nhs_records.const import (
    CONF_STATE, CONF_EMAIL, CONF_PASSWORD, CONF_PERSON, CONF_SIDECAR_URL, DOMAIN,
)


def record(*items):
    return {"testResults": {"data": [
        {"id": i, "date": {"value": d}, "description": desc} for i, d, desc in items]}}


R1 = ("a1", "2026-12-14T00:00:00Z", "Pathology - TSH")
R2 = ("b2", "2026-11-02T00:00:00Z", "Pathology - Full blood count")
R3 = ("c3", "2026-12-15T00:00:00Z", "Pathology - Serum electrolyte levels")


def make_entry(hass, person="alex", name="Alex"):
    e = MockConfigEntry(domain=DOMAIN, unique_id=f"person.{person}", title=name, data={
        CONF_PERSON: f"person.{person}", CONF_EMAIL: f"{person}@x.y", CONF_PASSWORD: "pw",
        CONF_SIDECAR_URL: "http://nhs-login:8099", CONF_STATE: {}})
    e.add_to_hass(hass)
    return e


@pytest.fixture
def api():
    with patch("custom_components.nhs_records.coordinator.NhsApi") as cls, \
         patch("custom_components.nhs_records.coordinator.SidecarLogin") as login_cls:
        a = MagicMock()
        a.record = AsyncMock(return_value=record(R2, R1))
        a.appointments = AsyncMock(return_value={})
        a.test_result_detail = AsyncMock(side_effect=lambda rid: f"detail for {rid}")
        cls.return_value = a
        login_cls.return_value.start = AsyncMock(return_value={"status": "rate_limited", "message": "15 minutes"})
        yield a


async def setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_count_order_and_latest(hass, api):
    await setup(hass, make_entry(hass))
    s = hass.states.get("sensor.nhs_alex_test_results")
    assert s.state == "2"
    assert [r["id"] for r in s.attributes["results"]] == ["a1", "b2"]  # newest first
    assert s.attributes["results"][0]["detail"] == "detail for a1"
    latest = hass.states.get("sensor.nhs_alex_latest_test_result")
    assert latest.state == "Pathology - TSH"
    assert latest.attributes["date"] == "2026-12-14T00:00:00Z"
    assert latest.attributes["detail"] == "detail for a1"


async def test_detail_fetched_only_for_new_ids(hass, api):
    entry = make_entry(hass)
    await setup(hass, entry)
    assert api.test_result_detail.await_count == 2
    coord = entry.runtime_data
    await coord.async_refresh()
    assert api.test_result_detail.await_count == 2
    api.record.return_value = record(R2, R1, R3)
    await coord.async_refresh()
    assert api.test_result_detail.await_count == 3


async def test_failed_detail_is_retried_next_refresh(hass, api):
    api.test_result_detail.side_effect = [Exception("boom"), "ok", "ok2"]
    entry = make_entry(hass)
    await setup(hass, entry)
    first = hass.states.get("sensor.nhs_alex_test_results").attributes["results"]
    assert any(r["detail"] is None for r in first)
    await entry.runtime_data.async_refresh()
    assert api.test_result_detail.await_count >= 3


async def test_entities_unavailable_when_refresh_fails(hass, api):
    entry = make_entry(hass)
    await setup(hass, entry)
    api.record.side_effect = NhsAuthExpired()  # then sidecar says rate limited
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nhs_alex_test_results").state == STATE_UNAVAILABLE


async def test_two_people_get_separate_devices_and_entities(hass, api):
    await setup(hass, make_entry(hass, "alex", "Alex"))
    await setup(hass, make_entry(hass, "sam", "Sam"))
    assert hass.states.get("sensor.nhs_alex_test_results") is not None
    assert hass.states.get("sensor.nhs_sam_test_results") is not None
