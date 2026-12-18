from datetime import date as _date

from custom_components.nhs_records import ai

DATA = {
    "test_results": [{"date": "2026-12-14T00:00:00Z", "description": "Pathology - TSH", "detail": "Result: Satisfactory\nSerum TSH level 0.68 mu/L [0.38 - 5.33]"}],
    "medications": {"current": [{"date": "2026-11-24T00:00:00+00:00", "name": "Medicine A 10mg", "details": ["ONE a day"], "type": "repeat"}],
                    "acute": [{"date": "2026-12-16T00:00:00+00:00", "name": "Course B 200mg", "details": [], "type": "course"},
                              {"date": "2026-06-24T00:00:00+00:00", "name": "Old Antibiotic 250mg", "details": [], "type": "course"}],
                    "past": []},
    "courses": [{"name": "Medicine A 10mg", "status": "Issued", "last_issued": "2026-11-24"}],
    "appointments": {"upcoming": [{"start": "2027-01-05T09:30:00", "title": "Dr A - Review", "status": None}], "past": [{"start": "2026-12-14T12:05:00", "title": "Nurse - Blood test", "status": None}]},
    "actions": [{"summary": "Read message from GP SURGERY"}],
    "messages": [{"sender": "GP SURGERY", "date": "2026-12-12T09:00:00Z", "body": "Please book a review", "read": False}],
    "documents": [{"date": "2026-10-13T00:00:00Z", "name": "Letter", "text": "Referral to the sleep clinic", "kind": "doc"}],
}


def test_prompt_contains_each_part_of_the_record():
    p = ai.build_review_prompt(DATA, today="2026-12-18")
    for expected in ("2026-12-18", "Pathology - TSH", "0.68 mu/L", "Medicine A 10mg", "Dr A - Review", "Nurse - Blood test",
                     "Read message from GP SURGERY", "Please book a review", "Referral to the sleep clinic"):
        assert expected in p


def test_prompt_is_capped_so_a_long_record_cannot_overflow_the_model():
    big = {**DATA, "test_results": [{"date": "2026-01-01", "description": f"Test {i}", "detail": "x" * 5000} for i in range(60)]}
    assert len(ai.build_review_prompt(big, today="2026-12-18")) <= ai.MAX_PROMPT_CHARS


def test_instructions_say_what_the_ai_must_not_do():
    low = ai.INSTRUCTIONS.lower()
    assert "not medical advice" in low and "do not diagnose" in low and "do not invent" in low


def test_other_home_assistant_sensors_are_included_when_given():
    p = ai.build_review_prompt(DATA, today="2026-12-18", extra=[("Resting heart rate", "74", "bpm"), ("Sleep score", "48", "")])
    assert "OTHER HEALTH DATA" in p and "Resting heart rate: 74 bpm" in p and "Sleep score: 48" in p


def test_no_extra_section_when_nothing_given():
    assert "OTHER HEALTH DATA" not in ai.build_review_prompt(DATA, today="2026-12-18")


def test_measurements_from_the_gp_record_are_in_the_prompt():
    d = {**DATA, "measurements": {"height_m": [{"date": "2026-09-28T10:11:55+00:00", "value": 1.71}],
                                  "weight_kg": [{"date": "2026-09-28T10:11:55+00:00", "value": 98.0}],
                                  "bmi": [{"date": "2026-09-28T10:11:55+00:00", "value": 33.51}]}}
    p = ai.build_review_prompt(d, today="2026-12-18")
    assert "Height 1.71 m" in p and "Weight 98.0 kg" in p and "BMI 33.51" in p


def test_other_sensors_survive_the_length_cap_even_with_a_huge_record():
    huge = {**DATA,
            "test_results": [{"date": "2026-01-01", "description": f"Test {i}", "detail": "x" * 5000} for i in range(60)],
            "documents": [{"date": "2026-01-01", "name": f"Doc {i}", "text": "y" * 5000} for i in range(30)],
            "messages": [{"sender": "S", "date": "2026-01-01", "body": "z" * 5000, "read": False} for _ in range(20)]}
    p = ai.build_review_prompt(huge, today="2026-12-18", extra=[("Resting heart rate", "74", "bpm")])
    assert len(p) <= ai.MAX_PROMPT_CHARS
    assert "Resting heart rate: 74 bpm" in p and "Medicine A 10mg" in p and "Dr A - Review" in p


def test_medicines_are_separated_by_kind_and_show_their_issue_dates():
    p = ai.build_review_prompt(DATA, today="2026-12-18")
    assert "REPEAT MEDICINES" in p and "Medicine A 10mg" in p and "2026-11-24" in p
    assert "RECENT ONE-OFF COURSES" in p and "Course B 200mg" in p and "2026-12-16" in p
    older = p[p.index("OLDER ONE-OFF COURSES"):]
    assert "Old Antibiotic 250mg" in older and "Course B 200mg" not in older and "2026-06-24" in older
    assert "CURRENT MEDICINES" not in p


def test_instructions_stop_the_ai_assuming_old_courses_are_still_being_taken():
    low = ai.INSTRUCTIONS.lower()
    assert "issue date" in low and "not when" in low and "finished" in low


def test_cancelled_appointments_are_labelled_in_the_prompt():
    d = {**DATA, "appointments": {"upcoming": [{"start": "2026-12-18T09:35:00+00:00", "title": "GP appointment", "status": "cancelled"}], "past": []}}
    assert "GP appointment (cancelled)" in ai.build_review_prompt(d, today="2026-12-18")



def test_a_sensor_is_described_by_today_yesterday_and_two_days_ago():
    daily = [(_date(2026, 12, 15), 62.0), (_date(2026, 12, 16), 55.0), (_date(2026, 12, 17), 70.0)]
    line = ai.describe_series("Sleep score", "", "48", daily, today=_date(2026, 12, 18))
    assert line == "Sleep score: today 48, yesterday 70, 2 days ago 55, 3 days ago 62"


def test_units_are_shown_and_days_without_data_are_skipped():
    daily = [(_date(2026, 12, 17), 73.0), (_date(2026, 12, 15), 75.4)]
    line = ai.describe_series("Resting heart rate", "bpm", "74", daily, today=_date(2026, 12, 18))
    assert line == "Resting heart rate: today 74 bpm, yesterday 73 bpm, 3 days ago 75.4 bpm"


def test_a_value_that_has_not_changed_for_days_is_flagged():
    daily = [(_date(2026, 12, 18) - __import__("datetime").timedelta(days=d), 104.3) for d in range(1, 125)]
    line = ai.describe_series("Weight", "kg", "104.3", sorted(daily), today=_date(2026, 12, 18))
    assert line.startswith("Weight: today 104.3 kg, yesterday 104.3 kg, 2 days ago 104.3 kg, 3 days ago 104.3 kg")
    assert line.endswith("unchanged for 125 days, so there may be no new reading")


def test_a_sensor_with_no_history_is_just_its_current_value():
    assert ai.describe_series("HRV status", "", "balanced", [], today=_date(2026, 12, 18)) == "HRV status: balanced"


def test_ready_made_lines_can_be_passed_as_the_other_data():
    p = ai.build_review_prompt(DATA, today="2026-12-18", extra=["Sleep score: today 48, yesterday 70"])
    assert "- Sleep score: today 48, yesterday 70" in p


def test_instructions_require_a_section_on_sleep_activity_and_weight_trends():
    low = ai.INSTRUCTIONS.lower()
    assert "sleep, activity and weight" in low and "last few days" in low and "has not changed for days" in low


def test_a_long_list_of_sensors_is_trimmed_by_whole_lines_never_mid_line():
    extra = [f"Sensor {i}: today 1234567, yesterday 7654321, 2 days ago 1111111" for i in range(80)]
    p = ai.build_review_prompt(DATA, today="2026-12-18", extra=extra)
    lines = [ln for ln in p.splitlines() if ln.startswith("- Sensor ")]
    assert lines and all(ln.endswith("2 days ago 1111111") for ln in lines)
    assert "..." in p  # and it says something was left out


def test_the_whole_sensor_list_fits_when_it_is_a_normal_size():
    extra = [f"Sensor {i}: today 48, yesterday 70, 2 days ago 55, 3 days ago 62" for i in range(28)]
    p = ai.build_review_prompt(DATA, today="2026-12-18", extra=extra)
    assert "- Sensor 27: today 48" in p
