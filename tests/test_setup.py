"""Setting up a linked person in a real Home Assistant, with a stand-in for the NHS client (see standin.py)."""
from __future__ import annotations

import asyncio
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nhs_records import ai
from custom_components.nhs_records.const import CONF_AI_ENTITY, CONF_AI_SCHEDULE, DOMAIN, SCHEDULE_OFF

from tests.standin import StandInClient

DATA = {"person": "person.sam", "email": "sam@example.com", "password": "secret", "device_cookie": "cookie-1"}
NEEDS_READING = [{"id": "letter-1", "type": "Letter", "description": "Clinic letter", "actionRequired": True}]


class _patch_all:
    def __init__(self, client: StandInClient) -> None:
        self._patches = [patch(f"custom_components.nhs_records.{m}.new_client", lambda: client)
                         for m in ("coordinator", "config_flow")]
        self._patches.append(patch("custom_components.nhs_records._ensure_panel", return_value=None))
        self._patches.append(patch("custom_components.nhs_records.async_setup", return_value=True))

    def __enter__(self):
        for p in self._patches:
            p.start()

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()


async def _setup(hass, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _todo_uids(hass, entity_id: str) -> list[str]:
    items = await hass.services.async_call("todo", "get_items", {"entity_id": entity_id}, blocking=True,
                                           return_response=True)
    return [i["uid"] for i in items[entity_id]["items"]]


async def test_a_ticked_off_item_stays_hidden_after_a_restart(hass):
    client = StandInClient(attachments=NEEDS_READING)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")
    with _patch_all(client):
        await _setup(hass, entry)
        todo = "todo.nhs_sam_to_do"
        assert await _todo_uids(hass, todo) == ["document-letter-1"]
        await hass.services.async_call("todo", "update_item", {"entity_id": todo, "item": "document-letter-1",
                                                                "status": "completed"}, blocking=True)
        assert await _todo_uids(hass, todo) == []
        # A restart is an unload and a fresh setup: the first refresh must already leave the item out.
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert await _todo_uids(hass, todo) == []


async def test_the_new_device_cookie_is_on_disk_as_soon_as_the_login_finishes(hass, hass_storage):
    client = StandInClient(next_device="cookie-2")
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")
    with _patch_all(client):
        await _setup(hass, entry)
    assert client.logins[0]["device"] == "cookie-1"
    assert hass_storage[f"{DOMAIN}_{entry.entry_id}_device"]["data"] == {"cookie": "cookie-2"}
    # The next login uses the saved cookie, not the one from setup.
    with _patch_all(client):
        await entry.runtime_data.async_refresh()
    assert client.logins[-1]["device"] == "cookie-2"


async def test_a_background_refresh_never_texts_a_code_and_asks_to_reauthenticate(hass):
    client = StandInClient(needs_code=True)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")
    with _patch_all(client):
        await _setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert client.codes_sent == 0 and client.logins[0]["send_code"] is False
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress_by_handler(DOMAIN)] == ["reauth"]


async def test_unloading_cancels_a_review_that_is_still_running(hass):
    client = StandInClient()
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, options={CONF_AI_ENTITY: "ai_task.helper", CONF_AI_SCHEDULE: SCHEDULE_OFF},
                            unique_id="person.sam", title="Sam")
    never = asyncio.Event()

    async def slow_ai(*_args):
        await never.wait()
        return "done"

    with _patch_all(client), patch.object(ai, "generate_text", slow_ai):
        await _setup(hass, entry)
        coordinator = entry.runtime_data
        await coordinator.async_ai_review()
        await asyncio.sleep(0)
        task = coordinator._review_task
        assert task is not None and not task.done()
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert task.cancelled()


async def test_linking_a_person_with_a_text_message_code(hass):
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    client = StandInClient(needs_code=True)
    with _patch_all(client):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            "person": "person.sam", "email": " sam@example.com ", "password": "secret"})
        assert result["step_id"] == "code" and client.codes_sent == 1
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "000000"})
        assert result["errors"] == {"base": "invalid_code"}
        client.needs_code = False  # trusted from here on, so the first refresh after setup works
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": " 123456 "})
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Sam"
    assert result["data"] == {"person": "person.sam", "email": "sam@example.com", "password": "secret",
                              "device_cookie": "cookie-2"}


async def test_three_wrong_codes_end_the_attempt(hass):
    client = StandInClient(needs_code=True)
    with _patch_all(client):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {
            "person": "person.sam", "email": "sam@example.com", "password": "secret"})
        for _ in range(3):
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "000000"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "code_failed"


async def _reauth(hass, client: StandInClient, password: str | None):
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")
    entry.add_to_hass(hass)
    with _patch_all(client):
        result = await entry.start_reauth_flow(hass)
        assert result["step_id"] == "reauth_confirm"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {} if password is None else {"password": password})
        await hass.async_block_till_done()
    return entry, result


async def test_reauth_with_the_password_left_blank_keeps_the_stored_one(hass):
    client = StandInClient()
    entry, result = await _reauth(hass, client, None)
    assert result["reason"] == "reauth_successful"
    assert client.logins[0]["password"] == "secret"
    assert entry.data["password"] == "secret" and entry.data["device_cookie"] == "cookie-2"


async def test_reauth_with_a_new_password_signs_in_with_it_and_stores_it(hass):
    client = StandInClient(password="changed")
    entry, result = await _reauth(hass, client, "changed")
    assert result["reason"] == "reauth_successful"
    assert client.logins[0]["password"] == "changed"
    assert entry.data["password"] == "changed"


async def test_reauth_with_a_wrong_new_password_says_so_and_keeps_the_stored_one(hass):
    client = StandInClient(password="secret")
    entry, result = await _reauth(hass, client, "typo")
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data["password"] == "secret"


async def test_removing_a_person_deletes_their_saved_cookie_and_record(hass, hass_storage):
    client = StandInClient()
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")
    with _patch_all(client):
        await _setup(hass, entry)
        assert f"{DOMAIN}_{entry.entry_id}_device" in hass_storage
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
    assert not [k for k in hass_storage if entry.entry_id in k]
