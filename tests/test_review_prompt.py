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
    "messages": [{"sender": "GP SURGERY", "date": "2026-12-12T09:00:00Z", "body": "Please book a review"}],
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
            "messages": [{"sender": "S", "date": "2026-01-01", "body": "z" * 5000} for _ in range(20)]}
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
    extra = [f"Sensor {i}: today 1234567, yesterday 7654321, 2 days ago 1111111" for i in range(200)]
    p = ai.build_review_prompt(DATA, today="2026-12-18", extra=extra)
    lines = [ln for ln in p.splitlines() if ln.startswith("- Sensor ")]
    assert lines and all(ln.endswith("2 days ago 1111111") for ln in lines)
    assert "..." in p  # and it says something was left out


def test_the_whole_sensor_list_fits_when_it_is_a_normal_size():
    extra = [f"Sensor {i}: today 48, yesterday 70, 2 days ago 55, 3 days ago 62" for i in range(28)]
    p = ai.build_review_prompt(DATA, today="2026-12-18", extra=extra)
    assert "- Sensor 27: today 48" in p


def _days(values, today=_date(2026, 12, 18)):
    from datetime import timedelta
    return [(today - timedelta(days=n), v) for n, v in enumerate(values, 1)]


def test_a_reading_far_from_the_month_before_is_marked_unusual():
    history = _days([60.0] * 7 + [58.0, 62.0] * 15)
    odd = ai.read_series("Resting heart rate", "bpm", "80", history, _date(2026, 12, 18))
    normal = ai.read_series("Resting heart rate", "bpm", "61", history, _date(2026, 12, 18))
    assert odd.unusual and "unusually high" in odd.full and "7-day average 60, month before 60" in odd.full
    assert not normal.unusual and odd.score > normal.score


def test_a_running_total_is_judged_on_yesterday_because_today_is_not_over():
    r = ai.read_series("Steps", "", "300", _days([9000.0] + [8000.0, 9000.0] * 20), _date(2026, 12, 18), running_total=True)
    assert r.full.startswith("Steps: so far today 300, yesterday 9000") and not r.unusual


def test_when_sensors_do_not_fit_the_most_unusual_are_kept_and_the_rest_are_named():
    readings = [ai.Reading(f"S{i}", f"S{i}: " + "x" * 200, f"S{i}: " + "x" * 60, score=i) for i in range(100)]
    prompt, left_out = ai.build_review(DATA, "2026-12-18", readings)
    assert "- S99: " in prompt and "- S0: " not in prompt and "S0" in left_out and "S99" not in left_out
    assert len(prompt) <= ai.MAX_PROMPT_CHARS


def test_a_bigger_context_window_lets_through_more_of_a_letter():
    d = {**DATA, "documents": [], "messages": [{"date": "2026-12-01", "kind": "letter", "title": "Clinical letter", "sender": "H", "body": "word " * 700}] * 4,
         "test_results": [{"date": "2026-01-01", "description": f"T{i}", "detail": "x" * 5000} for i in range(8)]}
    small, big = (ai.build_review_prompt(d, "2026-12-18", max_chars=ai.prompt_chars(t)) for t in (8192, 32768))
    assert big.count("word") > small.count("word") > 200


def test_prompt_size_follows_the_context_window():
    assert 6000 <= ai.prompt_chars(8192) <= ai.MAX_PROMPT_CHARS + 100
    assert ai.prompt_chars(2048) == ai.SMALLEST_PROMPT_CHARS
    assert ai.prompt_chars(8192) < ai.prompt_chars(16384) < ai.prompt_chars(131072) < ai.prompt_chars(262144)


def test_the_prompt_always_leaves_room_to_think_and_answer():
    for tokens in (8192, 32768, 131072, 262144):
        assert ai.prompt_chars(tokens) / 2.33 <= tokens * 0.6 + 1


def test_cloud_services_are_not_limited_more_than_their_window():
    assert ai.prompt_chars(ai.CLOUD_CONTEXT_TOKENS) > ai.prompt_chars(131072)


def _long_record(n=60):
    return {**DATA,
            "test_results": [{"date": f"2026-01-{i % 28 + 1:02d}", "description": f"RESULT{i}", "detail": "r " * 900} for i in range(n)],
            "documents": [{"date": f"{2026 - i // 12}-{12 - i % 12:02d}-01", "name": f"LETTER{i}", "text": "w " * 3000} for i in range(n)],
            "visits": [{"date": f"{2026 - i // 12}-{12 - i % 12:02d}-02", "role": "GP", "entries": [{"type": "Note", "text": f"VISIT{i} " + "v " * 900}]} for i in range(n)],
            "test_values": [{"name": f"VALUE{i}", "value": 1, "flag": "high"} for i in range(n)]}


def test_a_large_window_gets_more_items_not_only_longer_ones():
    counts = []
    for tokens in (8192, 32768, 131072):
        limit = ai.prompt_chars(tokens)
        p = ai.build_review_prompt(_long_record(), "2026-12-18", max_chars=limit)
        assert len(p) <= limit
        counts.append([p.count(w) for w in ("LETTER", "RESULT", "VISIT", "VALUE")])
    assert all(x <= y for x, y in zip(counts[0], counts[1], strict=True))
    assert all(x < y for x, y in zip(counts[1], counts[2], strict=True))


def test_a_record_that_fits_a_large_window_is_sent_whole():
    d = {**DATA, "documents": [{"date": f"2026-0{i + 1}-01", "name": f"L{i}", "text": "w " * 4500 + f"END{i}"} for i in range(9)]}
    p = ai.build_review_prompt(d, "2026-12-18", max_chars=ai.prompt_chars(131072))
    assert all(f"END{i}" in p for i in range(9)) and "..." not in p


def test_every_item_is_sent_when_there_is_room_for_it():
    d = {**DATA, "visits": [{"date": f"{2026 - i // 12}-{12 - i % 12:02d}-02", "role": "GP", "entries": [{"type": "Note", "text": f"VISIT{i}."}]} for i in range(200)]}
    p = ai.build_review_prompt(d, "2026-12-18", max_chars=ai.prompt_chars(131072))
    assert p.count("VISIT") - p.count("GP VISITS") == 200


def test_newest_items_are_kept_when_a_large_window_is_not_enough():
    p = ai.build_review_prompt(_long_record(300), "2026-12-18", max_chars=ai.prompt_chars(131072))
    assert "LETTER0:" in p and "LETTER299:" not in p


def test_space_a_short_section_does_not_need_goes_to_the_others():
    assert ai.share([10, 1000, 1000], [1, 1, 1], 310) == [10, 150, 150]
    assert ai.share([10, 20], [1, 1], 1000) == [10, 20]


def test_long_letters_get_shorter_before_a_sensor_is_left_out():
    readings = [ai.Reading(f"S{i}", f"S{i}: " + "x" * 150, f"S{i}: " + "x" * 95) for i in range(28)]
    d = {**DATA, "documents": [{"date": "2026-12-01", "name": "Letter", "text": "word " * 1000}] * 6,
         "test_results": [{"date": "2026-01-01", "description": f"T{i}", "detail": "y" * 1000} for i in range(8)]}
    prompt, left_out = ai.build_review(d, "2026-12-18", readings)
    assert left_out == [] and prompt.count("word") > 50 and len(prompt) <= ai.MAX_PROMPT_CHARS


def test_gp_visits_are_in_the_prompt_without_staff_names_or_repeats():
    d = {**DATA, "visits": [
        {"date": "2026-12-14T09:00:00Z", "by": "Mr A Nurse", "role": "Nurse", "entries": [
            {"type": "Note", "text": "Discussed sleep"}, {"type": "Medication", "text": "Repeated elsewhere"}]},
        {"date": "2026-12-13T09:00:00Z", "by": "Ms B", "role": None, "entries": [{"type": "Test result", "text": "Only a result"}]}]}
    p = ai.build_review_prompt(d, "2026-12-18")
    assert "- 2026-12-14 Nurse: Discussed sleep" in p
    assert not [x for x in ("Mr A Nurse", "Repeated elsewhere", "Only a result") if x in p]
