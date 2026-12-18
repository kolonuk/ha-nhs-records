from custom_components.nhs_records import ai

DATA = {
    "test_results": [{"date": "2026-12-14T00:00:00Z", "description": "Pathology - TSH", "detail": "Result: Satisfactory\nSerum TSH level 0.68 mu/L [0.38 - 5.33]"}],
    "medications": {"current": [{"name": "Medicine A 10mg", "details": ["ONE a day"]}], "acute": [], "past": []},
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
