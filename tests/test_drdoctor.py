"""DrDoctor hospital letters: reading the page, and how the refresh treats them."""
from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.nhs_records import drdoctor
from custom_components.nhs_records.const import CONF_DRDOCTOR, CONF_THIRD_PARTY, DOMAIN
from custom_components.nhs_records.device import save_device
from custom_components.nhs_records.drdoctor import DrDoctorError, parse_letters
from custom_components.nhs_records.nhs_client import NhsNeedsCode

from tests.standin import LETTER, StandInClient, StandInDrDoctor
from tests.test_setup import DATA, _patch_all, _setup

ON = {CONF_THIRD_PARTY: {CONF_DRDOCTOR: True}}
A, B = "11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"


def _card(uid: str, day: str, kind: str) -> str:
    return f"""<li><div class="card__container"><div class="letters-details">
      <h2 id="letter-received-{uid}">Letter received <time datetime="{day}">a day</time></h2><h3 class="x">{kind}</h3>
      <img class="card__logo" src="/l.svg" alt="Example Hospital logo"></div>
      <a href="/letters/{uid}.pdf" id="view-letter-{uid}">View letter (98KB)</a></div></li>"""


def _page(*cards: str, title: str = "Letters - DrDoctor") -> str:
    return f"<html><head><title>{title}</title></head><body><h1>Letters</h1><ol>{''.join(cards)}</ol></body></html>"


def test_letters_are_read_newest_first():
    out = parse_letters(_page(_card(A, "2026-01-02", "New appointment letter"), _card(B, "2026-02-03", "New clinical letter")))
    assert out == [
        {"id": f"drdoctor-{B}", "date": "2026-02-03", "name": "Clinical letter", "hospital": "Example Hospital", "extension": "pdf"},
        {"id": f"drdoctor-{A}", "date": "2026-01-02", "name": "Appointment letter", "hospital": "Example Hospital", "extension": "pdf"}]


def test_a_page_with_no_letters_is_an_empty_list():
    assert parse_letters(_page()) == []


@pytest.mark.parametrize("body", [
    _page(title="Login - My DrDoctor"),
    _page(_card(A, "2026-01-02", "New letter").replace(f"/letters/{A}.pdf", "/letters/new-style.pdf")),
    _page(_card(A, "2026-01-02", "New letter").replace(f"/letters/{A}.pdf", "/documents/1")),
    _page(_card(A, "2026-01-02", "New letter").replace("datetime=", "data-day=")),
])
def test_a_changed_page_is_an_error_not_an_empty_list(body):
    with pytest.raises(DrDoctorError):
        parse_letters(body)


@pytest.mark.parametrize("url, ok", [
    ("https://my.drdoctor.co.uk/letters", True), ("https://auth.login.nhs.uk/authorize", True),
    ("http://my.drdoctor.co.uk/letters", False), ("https://drdoctor.co.uk.example.com/", False),
    ("https://notdrdoctor.co.uk/", False)])
def test_sign_in_only_follows_drdoctor_and_nhs_login(url, ok):
    assert drdoctor._trusted(url) is ok


def _letters_from(standin: StandInDrDoctor):
    return patch("custom_components.nhs_records.coordinator.new_drdoctor_client", lambda: standin)


def _entry(options=None) -> MockConfigEntry:
    return MockConfigEntry(domain=DOMAIN, data=DATA, options=options or {}, unique_id="person.sam", title="Sam")


async def test_letters_are_not_fetched_unless_turned_on(hass):
    dr = StandInDrDoctor()
    with _patch_all(StandInClient()), _letters_from(dr):
        await _setup(hass, _entry())
    assert dr.used == [] and hass.states.get("sensor.nhs_sam_drdoctor") is None


async def test_letters_appear_with_their_text_and_the_replaced_cookie_is_kept(hass, hass_storage):
    dr, entry = StandInDrDoctor(), _entry(ON)
    with _patch_all(StandInClient(next_device="cookie-2")), _letters_from(dr):
        await _setup(hass, entry)
        state = hass.states.get("sensor.nhs_sam_drdoctor")
        assert state.state == "1" and state.attributes["items"][0]["text"] == "The text of the letter"
        assert hass.states.get("sensor.nhs_sam_drdoctor_latest").state == "2026-02-03"
        assert dr.used == ["cookie-2"]  # the cookie the NHS App sign-in had just been given
        assert hass_storage[f"{DOMAIN}_{entry.entry_id}_device"]["data"] == {"cookie": "cookie-2-drdoctor"}
        await entry.runtime_data.async_refresh()
    assert dr.downloads == [LETTER["id"]], "each letter is downloaded once"
    assert dr.closed


async def test_a_refresh_uses_a_cookie_that_something_else_saved(hass):
    client, entry = StandInClient(), _entry()
    with _patch_all(client):
        await _setup(hass, entry)
        await save_device(hass, entry.entry_id, "saved-by-something-else")
        await entry.runtime_data.async_refresh()
    assert client.logins[-1]["device"] == "saved-by-something-else"


@pytest.mark.parametrize("error", [DrDoctorError("page changed"), NhsNeedsCode("needs a code"), KeyError("redirect_uri")])
async def test_a_drdoctor_failure_keeps_the_nhs_record_and_says_so(hass, error):
    entry = _entry(ON)
    with _patch_all(StandInClient()), _letters_from(StandInDrDoctor(error=error)):
        await _setup(hass, entry)
    assert entry.runtime_data.last_update_success
    state = hass.states.get("sensor.nhs_sam_drdoctor")
    assert state.state == "unknown" and state.attributes["error"]
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN), "must not ask to re-authenticate the NHS"


async def test_letters_already_read_stay_when_a_later_refresh_fails(hass):
    dr, entry = StandInDrDoctor(), _entry(ON)
    with _patch_all(StandInClient()), _letters_from(dr):
        await _setup(hass, entry)
        dr.error = DrDoctorError("down")
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    state = hass.states.get("sensor.nhs_sam_drdoctor")
    assert state.state == "1" and state.attributes["error"] == "down"


async def test_only_letters_that_arrive_later_are_announced_and_a_restart_does_not_repeat_them(hass):
    dr, entry = StandInDrDoctor(), _entry(ON)
    event = "event.nhs_sam_drdoctor_new"
    with _patch_all(StandInClient()), _letters_from(dr):
        await _setup(hass, entry)
        assert hass.states.get(event).state == "unknown", "letters that were already there are not news"
        dr.listed = [{**LETTER, "id": "drdoctor-letter-2", "date": "2026-03-04"}, LETTER]
        changes = async_capture_events(hass, "state_changed")
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        state = hass.states.get(event)
        assert state.attributes["event_type"] == "new_letter" and state.attributes["date"] == "2026-03-04"
        assert "text" not in state.attributes
        announced = state.state
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert hass.states.get(event).state == announced
    assert changes


async def test_the_option_is_grouped_and_turning_it_off_removes_the_entities(hass):
    dr, entry = StandInDrDoctor(), _entry()

    async def choose(on: bool) -> None:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"interval_hours": 24, "ai_schedule": "changed", "third_party": {"drdoctor": on}})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    with _patch_all(StandInClient()), _letters_from(dr):
        await _setup(hass, entry)
        await choose(True)
        assert entry.options[CONF_THIRD_PARTY] == {CONF_DRDOCTOR: True}
        assert hass.states.get("sensor.nhs_sam_drdoctor").state == "1"
        await choose(False)
        assert hass.states.get("sensor.nhs_sam_drdoctor") is None
        assert hass.states.get("event.nhs_sam_drdoctor_new") is None
