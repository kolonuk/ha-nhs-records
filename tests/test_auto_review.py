"""When a review is written by itself, what is kept after a failure, and recovering an ended NHS session."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nhs_records import ai, coordinator
from custom_components.nhs_records.const import CONF_AI_ENTITY, CONF_AI_SCHEDULE, DOMAIN
from custom_components.nhs_records.nhs_client import NhsAuthExpired

from tests.standin import StandInClient
from tests.test_setup import DATA, _patch_all, _setup

REVIEW = "sensor.nhs_sam_ai_review"


class Ai:
    """Stands in for the AI: gives back the queued answers, then "A review"."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def __call__(self, hass, entity_id, task, instructions, attachments=None):
        self.prompts.append(instructions)
        answer = self.answers.pop(0) if self.answers else "A review"
        if isinstance(answer, Exception):
            raise answer
        return answer


async def _run(hass, helper: Ai, client: StandInClient, schedule: str | None, steps) -> None:
    options = {CONF_AI_ENTITY: "ai_task.helper", **({CONF_AI_SCHEDULE: schedule} if schedule else {})}
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, options=options, unique_id="person.sam", title="Sam")
    with _patch_all(client), patch.object(ai, "generate_text", helper):
        await _setup(hass, entry)
        await _settle(hass, entry)
        await steps(entry.runtime_data)
        await hass.config_entries.async_unload(entry.entry_id)


async def _settle(hass, entry_or_coordinator) -> None:
    c = getattr(entry_or_coordinator, "runtime_data", entry_or_coordinator)
    for _ in range(200):
        await asyncio.sleep(0.01)
        if not c.ai_busy and not c._wake.is_set() and (c._work_task is None or c._work_task.done() or c.ai_error):
            break
    await hass.async_block_till_done()


@pytest.mark.parametrize("schedule, reviews", [(None, 1), ("daily", 1), ("off", 0)])
async def test_a_first_review_is_written_unless_it_is_turned_off(hass, schedule, reviews):
    helper = Ai()

    async def steps(c):
        assert len(helper.prompts) == reviews

    await _run(hass, helper, StandInClient(), schedule, steps)


async def test_changed_means_the_record_changed_or_a_week_has_passed(hass):
    helper, client = Ai(), StandInClient()

    async def steps(c):
        await c.async_refresh()
        await _settle(hass, c)
        assert len(helper.prompts) == 1, "nothing changed"
        with patch.object(coordinator.normalise, "courses", lambda _raw: [{"name": "Medicine A", "status": "Issued"}]):
            await c.async_refresh()
            await _settle(hass, c)
            assert len(helper.prompts) == 2, "a new prescription"
            c.ai_review["updated"] = (dt_util.utcnow() - timedelta(days=8)).isoformat()
            await c.async_refresh()
            await _settle(hass, c)
            assert len(helper.prompts) == 3, "a week has passed"

    await _run(hass, helper, client, "changed", steps)


async def test_daily_writes_one_review_a_day(hass):
    helper = Ai()

    async def steps(c):
        await c.async_refresh()
        await _settle(hass, c)
        assert len(helper.prompts) == 1
        c.ai_review["updated"] = (dt_util.utcnow() - timedelta(hours=23)).isoformat()
        await c.async_refresh()
        await _settle(hass, c)
        assert len(helper.prompts) == 2

    await _run(hass, helper, StandInClient(), "daily", steps)


async def test_an_empty_answer_is_tried_again_with_less_text(hass):
    helper = Ai("")
    big = [{"id": "m", "date": "2026-01-01", "sender": "S", "source": "NHS App", "body": "z" * 900}] * 3
    results = [{"id": "r", "date": "2026-01-01", "description": f"T{i}", "detail": "x" * 1000} for i in range(8)]

    async def steps(c):
        c.data = {**c.data, "messages": big, "test_results": results}
        helper.prompts.clear()
        helper.answers = [""]
        assert await c._review()
        assert len(helper.prompts) == 2 and len(helper.prompts[1]) < len(helper.prompts[0])

    await _run(hass, helper, StandInClient(), "off", steps)


async def test_a_failure_is_shown_and_the_earlier_review_is_kept_then_tried_again(hass):
    helper = Ai("First review", RuntimeError("the AI is switched off"))

    async def steps(c):
        c.ai_review["updated"] = (dt_util.utcnow() - timedelta(days=2)).isoformat()
        with patch.object(coordinator, "AUTO_REVIEW_RETRY_SECONDS", 0.2):
            await c.async_refresh()
            await _settle(hass, c)
            state = hass.states.get(REVIEW)
            assert state.state == "Failed" and state.attributes["text"] == "First review"
            assert "switched off" in state.attributes["error"]
            await asyncio.sleep(0.5)
        await hass.async_block_till_done()
        state = hass.states.get(REVIEW)
        assert state.state == "Ready" and state.attributes["text"] == "A review" and state.attributes["error"] is None

    await _run(hass, helper, StandInClient(), "daily", steps)


async def test_the_prompt_can_be_checked_without_calling_the_ai(hass):
    helper = Ai()

    async def steps(c):
        out = await c.async_preview_prompt()
        assert out["prompt"].startswith(ai.INSTRUCTIONS) and out["record_characters"] <= out["record_limit"]
        assert out["context_tokens"] == ai.DEFAULT_CONTEXT_TOKENS and helper.prompts == []

    await _run(hass, helper, StandInClient(), "off", steps)


async def test_an_ended_session_signs_in_again_and_reads_the_section(hass):
    client, entry = StandInClient(), MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")
    calls = []

    async def hospital():
        calls.append(1)
        if len(calls) == 1:
            raise NhsAuthExpired("HTTP 401")
        return {}

    client.hospital = hospital
    with _patch_all(client):
        await _setup(hass, entry)
    assert len(calls) == 2 and len(client.logins) == 2 and entry.runtime_data.last_update_success


async def test_a_section_the_nhs_always_refuses_does_not_cause_a_second_sign_in_every_time(hass):
    client, entry = StandInClient(), MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")

    async def hospital():
        raise NhsAuthExpired("HTTP 403")

    client.hospital = hospital
    with _patch_all(client):
        await _setup(hass, entry)
        assert len(client.logins) == 2 and entry.runtime_data.last_update_success
        await entry.runtime_data.async_refresh()
    assert len(client.logins) == 3


async def test_saved_text_is_deleted_only_when_a_document_is_really_gone(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id="person.sam", title="Sam")
    with _patch_all(StandInClient()):
        await _setup(hass, entry)
    c = entry.runtime_data
    c._doc_cache = {"a": {"text": "A"}, "b": {"text": "B"}, "drdoctor-1": {"text": "L"}}
    await c._forget_old_text({"documents": [], "third_party": {}, "errors": {}})
    assert set(c._doc_cache) == {"a", "b"}, "an empty list deletes no documents; DrDoctor is off so its text goes"
    c._doc_cache["drdoctor-1"] = c._doc_cache["accurx-1"] = {"text": "L"}
    failed = {"documents": [{"id": "a"}], "third_party": {"DrDoctor": [], "Accurx": [{"files": []}]}, "errors": {"DrDoctor": "down"}}
    await c._forget_old_text(failed)
    assert set(c._doc_cache) == {"a", "drdoctor-1"}, "a source that failed keeps its text"


async def test_the_context_window_comes_from_the_ai_settings(hass):
    from homeassistant.helpers import entity_registry as er

    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain="ollama", options={"num_ctx": 32768.0})
    entry.add_to_hass(hass)
    local = er.async_get(hass).async_get_or_create("ai_task", "ollama", "x", config_entry=entry)
    cloud = MockConfigEntry(domain="anthropic")
    cloud.add_to_hass(hass)
    claude = er.async_get(hass).async_get_or_create("ai_task", "anthropic", "y", config_entry=cloud)
    assert ai.context_tokens(hass, local.entity_id) == 32768
    assert ai.context_tokens(hass, claude.entity_id) == ai.CLOUD_CONTEXT_TOKENS
    assert ai.context_tokens(hass, "ai_task.unknown") == ai.DEFAULT_CONTEXT_TOKENS
