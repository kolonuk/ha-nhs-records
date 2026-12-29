"""Entity ids must never change: Home Assistant ties history, dashboards and automations to them."""
from types import SimpleNamespace

from custom_components.nhs_records import button, calendar, event, sensor, todo
from custom_components.nhs_records.const import DOMAIN

ENTRY = SimpleNamespace(entry_id="abc", title="Sam")
COORDINATOR = SimpleNamespace(data={}, ai_entity=None, ai_busy=False)


def _all_entities():
    yield from (cls(COORDINATOR, ENTRY) for cls in (
        sensor.TestResultsSensor, sensor.LatestTestResultSensor, sensor.NextAppointmentSensor, sensor.MessagesSensor,
        sensor.ActionsSensor, sensor.AiReviewSensor, sensor.PrescriptionsSensor, sensor.MedicinesSensor,
        sensor.DocumentsSensor, sensor.HeightSensor, sensor.WeightRecordSensor, sensor.BmiRecordSensor,
        sensor.BloodPressureRecordSensor, sensor.TestValuesSensor, sensor.LettersSensor, sensor.LatestLetterSensor, event.NewLetterEvent,
        button.NhsAiReviewButton, button.NhsMarkReadButton, todo.NhsTodo, calendar.NhsCalendar))


def test_unique_ids_stay_the_same():
    assert sorted(e.unique_id for e in _all_entities()) == sorted(f"abc_{k}" for k in (
        "test_results", "latest_test_result", "next_appointment", "messages", "actions", "ai_review",
        "repeat_prescriptions", "medicines", "documents", "height", "weight_record", "bmi_record", "bp_record",
        "test_values", "ai_review_button", "mark_read_button", "todo", "calendar",
        "drdoctor_letters", "drdoctor_latest_letter", "drdoctor_new_letter"))


def test_every_entity_belongs_to_the_persons_device():
    for e in _all_entities():
        assert e.device_info["identifiers"] == {(DOMAIN, "abc")}
        assert e.device_info["name"] == "NHS Sam"
        assert e.has_entity_name
