"""Third-party services: reading their data, and how it joins the NHS messages."""
from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nhs_records.accurx import AccurxClient, parse_conversation
from custom_components.nhs_records.const import CONF_ACCURX, CONF_DRDOCTOR, CONF_THIRD_PARTY, DOMAIN
from custom_components.nhs_records.device import save_device
from custom_components.nhs_records.drdoctor import DrDoctorClient, parse_letters
from custom_components.nhs_records.nhs_client import NhsNeedsCode
from custom_components.nhs_records.portal import PortalError

from tests.standin import LETTER, TEXT, StandInClient, StandInPortal
from tests.test_setup import DATA, _patch_all, _setup

BOTH = {CONF_THIRD_PARTY: {CONF_DRDOCTOR: True, CONF_ACCURX: True}}
MESSAGES, LATEST, NEW = "sensor.nhs_sam_messages", "sensor.nhs_sam_latest_message_or_letter", "event.nhs_sam_new_message_or_letter"
A, B = "11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000"


# ---------------------------------------------------------------- DrDoctor's page
def _card(uid: str, day: str, kind: str) -> str:
    return f"""<li><div class="card__container"><div class="letters-details">
      <h2 id="letter-received-{uid}">Letter received <time datetime="{day}">a day</time></h2><h3 class="x">{kind}</h3>
      <img class="card__logo" src="/l.svg" alt="Example Hospital logo"></div>
      <a href="/letters/{uid}.pdf" id="view-letter-{uid}">View letter (98KB)</a></div></li>"""


def _page(*cards: str, title: str = "Letters - DrDoctor") -> str:
    return f"<html><head><title>{title}</title></head><body><h1>Letters</h1><ol>{''.join(cards)}</ol></body></html>"


def test_drdoctor_letters_are_read():
    out = parse_letters(_page(_card(A, "2026-01-02", "New appointment letter"), _card(B, "2026-02-03", "New clinical letter")))
    assert [(m["id"], m["date"], m["title"], m["sender"], m["kind"]) for m in out] == [
        (f"drdoctor-{A}", "2026-01-02", "Appointment letter", "Example Hospital", "letter"),
        (f"drdoctor-{B}", "2026-02-03", "Clinical letter", "Example Hospital", "letter")]
    assert parse_letters(_page()) == []


@pytest.mark.parametrize("body", [
    _page(title="Login - My DrDoctor"),
    _page(_card(A, "2026-01-02", "New letter").replace(f"/letters/{A}.pdf", "/letters/new-style.pdf")),
    _page(_card(A, "2026-01-02", "New letter").replace(f"/letters/{A}.pdf", "/documents/1")),
    _page(_card(A, "2026-01-02", "New letter").replace("datetime=", "data-day=")),
])
def test_a_changed_drdoctor_page_is_an_error_not_an_empty_list(body):
    with pytest.raises(PortalError):
        parse_letters(body)


# ---------------------------------------------------------------- Accurx's data
def _accurx(**part) -> dict:
    sms = {"id": "m1", "createdAt": "2026-03-03T09:00:00Z", "messageBody": "Please book", "attachments": [], **part}
    return {"workspaceName": "Example Practice", "messages": [{"itemType": "PatientSms", "sms": sms, "patientEmail": None}]}


def test_accurx_messages_and_their_attachments_are_read():
    files = [{"attachmentId": "f1", "fileName": "plan.docx", "isDeleted": False}, {"attachmentId": "f2", "fileName": "old.pdf", "isDeleted": True}]
    (m,) = parse_conversation("c1", _accurx(attachments=files))
    assert (m["id"], m["sender"], m["text"], m["kind"]) == ("accurx-m1", "Example Practice", "Please book", "message")
    assert m["files"] == [{"id": "accurx-f1", "name": "plan.docx", "extension": "docx", "conversation": "c1"}]
    assert parse_conversation("c1", _accurx(messageBody="<p>Hello</p>"))[0]["text"] == "Hello"
    assert "accurx.nhs.uk" in parse_conversation("c1", _accurx(messageBody=None))[0]["text"]


def test_what_the_person_sent_is_left_out():
    raw = _accurx()
    raw["messages"].append({"itemType": "PatientTriageRequest", "patientTriageRequest": {"id": "x", "createdAt": "2026-03-03"}})
    assert len(parse_conversation("c1", raw)) == 1


@pytest.mark.parametrize("raw", [{}, {"messages": [{"itemType": "PatientSms", "sms": {"body": "new shape"}}]},
                                 _accurx(attachments=[{"attachmentId": "../../other"}])])
def test_changed_accurx_data_is_an_error_not_an_empty_list(raw):
    with pytest.raises(PortalError):
        parse_conversation("c1", raw)


# ---------------------------------------------------------------- signing in
@pytest.mark.parametrize("client, url, ok", [
    (DrDoctorClient, "https://my.drdoctor.co.uk/letters", True), (AccurxClient, "https://accurx.nhs.uk/conversations", True),
    (AccurxClient, "https://auth.login.nhs.uk/authorize", True), (AccurxClient, "https://my.drdoctor.co.uk/", False),
    (DrDoctorClient, "http://my.drdoctor.co.uk/letters", False), (DrDoctorClient, "https://drdoctor.co.uk.example.com/", False),
    (DrDoctorClient, "https://notdrdoctor.co.uk/", False)])
def test_sign_in_only_follows_the_service_and_nhs_login(client, url, ok):
    assert client(None).trusted(url) is ok


# ---------------------------------------------------------------- in Home Assistant
def _use(client: StandInClient, drdoctor: StandInPortal, accurx: StandInPortal) -> ExitStack:
    stack = ExitStack()
    stack.enter_context(_patch_all(client))
    stack.enter_context(patch("custom_components.nhs_records.coordinator.new_drdoctor_client", lambda: drdoctor))
    stack.enter_context(patch("custom_components.nhs_records.coordinator.new_accurx_client", lambda: accurx))
    return stack


def _entry(options=None) -> MockConfigEntry:
    return MockConfigEntry(domain=DOMAIN, data=DATA, options=options or {}, unique_id="person.sam", title="Sam")


def _app(uid: str, day: str, body: str = "From the NHS App") -> dict:
    return {"id": uid, "sender": "GP SURGERY", "sentTime": f"{day}T09:00:00Z", "body": body}


async def _refresh(hass, entry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_every_source_is_in_one_list_newest_first_without_read_status(hass, hass_storage):
    client, dr, ax, entry = StandInClient(next_device="c"), StandInPortal([LETTER]), StandInPortal([TEXT]), _entry(BOTH)
    client.app_messages = [_app("1", "2026-01-01")]
    with _use(client, dr, ax):
        await _setup(hass, entry)
        state = hass.states.get(MESSAGES)
        assert state.state == "3" and state.attributes["errors"] == {}
        assert [(m["source"], m["body"]) for m in state.attributes["items"]] == [
            ("Accurx", "Please book a blood test"), ("DrDoctor", "The text of the letter"), ("NHS App", "From the NHS App")]
        assert not [k for m in state.attributes["items"] for k in m if "read" in k]
        latest = hass.states.get(LATEST)
        assert latest.state == "2026-02-04T09:00:00+00:00" and latest.attributes["source"] == "Accurx"
        assert dr.used == ["c"] and ax.used == ["c-portal"], "each sign-in uses the cookie the one before was given"
        assert hass_storage[f"{DOMAIN}_{entry.entry_id}_device"]["data"] == {"cookie": "c-portal-portal"}
        await _refresh(hass, entry)
    assert dr.downloads == ["drdoctor-letter-1"], "each file is downloaded once"
    assert dr.closed and ax.closed


async def test_nothing_is_fetched_from_a_service_that_is_off(hass):
    dr, ax = StandInPortal([LETTER]), StandInPortal([TEXT])
    with _use(StandInClient(), dr, ax):
        await _setup(hass, _entry())
    assert dr.used == ax.used == [] and hass.states.get(MESSAGES).state == "0"


async def test_a_refresh_uses_a_cookie_that_something_else_saved(hass):
    client, entry = StandInClient(), _entry()
    with _patch_all(client):
        await _setup(hass, entry)
        await save_device(hass, entry.entry_id, "saved-by-something-else")
        await _refresh(hass, entry)
    assert client.logins[-1]["device"] == "saved-by-something-else"


@pytest.mark.parametrize("error", [PortalError("page changed"), NhsNeedsCode("needs a code"), KeyError("redirect_uri")])
async def test_one_service_failing_does_not_affect_the_others_and_says_so(hass, error):
    entry = _entry(BOTH)
    with _use(StandInClient(), StandInPortal([LETTER], error=error), StandInPortal([TEXT])):
        await _setup(hass, entry)
    assert entry.runtime_data.last_update_success
    state = hass.states.get(MESSAGES)
    assert state.state == "1" and list(state.attributes["errors"]) == ["DrDoctor"]
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN), "must not ask to re-authenticate the NHS"


async def test_messages_stay_when_a_later_refresh_fails(hass):
    dr, entry = StandInPortal([LETTER]), _entry(BOTH)
    with _use(StandInClient(), dr, StandInPortal([TEXT])):
        await _setup(hass, entry)
        dr.error = PortalError("down")
        await _refresh(hass, entry)
    state = hass.states.get(MESSAGES)
    assert state.state == "2" and state.attributes["errors"] == {"DrDoctor": "down"}


@pytest.mark.parametrize("source, kind", [("NHS App", "message"), ("Accurx", "message"), ("DrDoctor", "letter"),
                                          ("GP record", "letter"), ("Hospital record", "letter")])
async def test_the_event_and_latest_sensor_react_to_every_source(hass, source, kind):
    client, dr, ax, entry = StandInClient(), StandInPortal([LETTER]), StandInPortal([TEXT]), _entry(BOTH)
    documents: list[dict] = []

    async def record():
        return {"documents": {"data": documents}}

    client.record = record
    with _use(client, dr, ax):
        await _setup(hass, entry)
        assert hass.states.get(NEW).state == "unknown", "what was already there is not news"
        day = "2026-05-05"
        if source == "NHS App":
            client.app_messages = [_app("9", day)]
        elif source == "Accurx":
            ax.listed = [TEXT, {**TEXT, "id": "accurx-2", "date": f"{day}T10:00:00Z", "text": "Another"}]
        elif source == "DrDoctor":
            dr.listed = [{**LETTER, "id": "drdoctor-2", "date": day}, LETTER]
        elif source == "GP record":
            documents.append({"documentIdentifier": "d1", "effectiveDate": {"value": f"{day}T00:00:00Z"}, "name": "Referral", "extension": "png"})
        else:
            client.attachments = [{"id": "h1", "type": "document", "description": "Clinic letter", "startDateTime": f"{day}T00:00:00Z"}]
        await _refresh(hass, entry)
        state = hass.states.get(NEW)
        assert (state.attributes["event_type"], state.attributes["source"]) == (kind, source)
        assert "body" not in state.attributes and "text" not in state.attributes
        latest = hass.states.get(LATEST)
        assert latest.attributes["source"] == source and latest.state != "unknown"
        # Neither another refresh nor a restart announces it again.
        await _refresh(hass, entry)
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get(NEW).state in (state.state, "unknown")


async def test_a_copy_that_arrives_later_by_another_route_is_not_announced_twice(hass):
    client, ax, entry = StandInClient(), StandInPortal([TEXT]), _entry(BOTH)
    with _use(client, StandInPortal([]), ax):
        await _setup(hass, entry)
        client.app_messages = [_app("7", "2026-02-04", TEXT["text"])]
        await _refresh(hass, entry)
    assert hass.states.get(MESSAGES).state == "1" and hass.states.get(NEW).state == "unknown"


async def test_letters_known_to_version_0_10_are_not_announced_after_updating(hass, hass_storage):
    entry = _entry(BOTH)
    hass_storage[f"{DOMAIN}_{entry.entry_id}_state"] = {"version": 1, "minor_version": 1, "key": f"{DOMAIN}_{entry.entry_id}_state",
                                                        "data": {"dismissed": [], "seen_letters": ["drdoctor-letter-1"]}}
    newer = {**LETTER, "id": "drdoctor-2", "date": "2026-05-05"}
    with _use(StandInClient(), StandInPortal([newer, LETTER]), StandInPortal([TEXT])):
        await _setup(hass, entry)
    assert hass.states.get(NEW).attributes["date"] == "2026-05-05"


async def test_entities_from_earlier_versions_are_removed(hass):
    entry = _entry()
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = [registry.async_get_or_create(p, DOMAIN, f"{entry.entry_id}_{k}", config_entry=entry).entity_id
           for p, k in (("button", "mark_read_button"), ("sensor", "drdoctor_letters"), ("event", "drdoctor_new_letter"))]
    with _patch_all(StandInClient()):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert not [e for e in old if registry.async_get(e)]


async def test_the_options_are_grouped_and_turning_a_service_off_removes_its_messages(hass):
    entry = _entry()

    async def choose(**on: bool) -> None:
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"interval_hours": 24, "ai_schedule": "changed", "third_party": on})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    with _use(StandInClient(), StandInPortal([LETTER]), StandInPortal([TEXT])):
        await _setup(hass, entry)
        await choose(accurx=True, drdoctor=True)
        assert hass.states.get(MESSAGES).state == "2"
        await choose(accurx=True, drdoctor=False)
        assert [m["source"] for m in hass.states.get(MESSAGES).attributes["items"]] == ["Accurx"]
