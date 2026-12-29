from datetime import date as _date
from datetime import datetime as _dt
from zoneinfo import ZoneInfo

from custom_components.nhs_records import normalise as n


def test_appointments_split_into_upcoming_and_past_with_clean_fields():
    out = n.appointments({
        "upcomingAppointments": [{"id": "u1", "startTime": "2027-01-05T09:30:00", "endTime": "2027-01-05T09:40:00",
                                  "location": "Main Surgery", "type": "Dr A - Review", "sessionName": "Review",
                                  "channel": 0, "telephoneNumber": None, "clinicians": []}],
        "pastAppointments": [{"id": "p1", "startTime": "2026-12-14T12:05:00", "endTime": None, "type": "Nurse - Blood Test"}],
    })
    assert out["upcoming"] == [{"id": "u1", "start": "2027-01-05T09:30:00", "end": "2027-01-05T09:40:00",
                                "title": "Dr A - Review", "session": "Review", "location": "Main Surgery",
                                "source": "gp", "status": None, "action_required": False}]
    assert out["past"][0]["id"] == "p1" and out["past"][0]["end"] is None and out["past"][0]["location"] is None


def test_appointments_tolerates_missing_sections():
    assert n.appointments({}) == {"upcoming": [], "past": []}
    assert n.appointments(None) == {"upcoming": [], "past": []}


def test_courses_keep_only_what_is_shown():
    out = n.courses({"courses": [{"id": "c1", "name": "Medicine 5mg", "details": "One daily", "lastIssueDate": "2026-11-01",
                                  "nextIssueDate": None, "lastRequested": None, "requestable": True, "other": "x"}]})
    assert out == [{"id": "c1", "name": "Medicine 5mg", "details": "One daily", "last_issued": "2026-11-01",
                    "next_issue": None, "last_requested": None, "requestable": True, "status": None}]
    assert n.courses(None) == []


def test_medications_flatten_nested_line_items():
    raw = {"acuteMedications": [{"date": "2026-10-01", "lineItems": [{"text": "Amoxicillin", "lineItems": [{"text": "7 days"}]}]}],
           "currentRepeatMedications": [{"date": "2026-11-02", "lineItems": [{"text": "Levothyroxine", "lineItems": []}]}],
           "discontinuedRepeatMedications": []}
    out = n.medications(raw)
    assert out["acute"] == [{"date": "2026-10-01", "name": "Amoxicillin", "details": ["7 days"], "type": "course"}]
    assert out["current"] == [{"date": "2026-11-02", "name": "Levothyroxine", "details": [], "type": "repeat"}]
    assert out["past"] == []


def test_medications_tolerates_missing_or_empty_line_items():
    assert n.medications({"acuteMedications": [{"date": "d", "lineItems": []}]})["acute"] == [{"date": "d", "name": "Medicine", "details": [], "type": "course"}]
    assert n.medications(None) == {"current": [], "acute": [], "past": []}


def test_documents_use_the_best_available_name_and_date_shapes():
    out = n.documents([
        {"documentIdentifier": "d1", "effectiveDate": {"value": "2026-09-01T00:00:00Z"}, "name": "Letter", "type": "Letter", "extension": "pdf", "isAvailable": True},
        {"documentIdentifier": "d2", "effectiveDate": "2026-08-01", "name": None, "term": "Discharge summary", "type": "Report", "extension": None, "isAvailable": False},
        {"documentIdentifier": "d3", "effectiveDate": None, "name": None, "term": None, "type": None},
    ])
    assert [d["name"] for d in out] == ["Letter", "Discharge summary", "Document"]
    assert [d["date"] for d in out] == ["2026-09-01T00:00:00Z", "2026-08-01", None]
    assert out[1]["available"] is False


def test_html_result_text_becomes_readable_plain_text():
    html = ('<html><head></head><body><table><tr id="r"><td>Result type</td><td>Pathology</td></tr>'
            '<tr id="r"><td><b>Result</b></td><td><b>Satisfactory</b></td></tr></table><br /><br />'
            'Specimen<br />Specimen Type: Blood<br />Serum TSH level     0.68 mu&#47;L [0.38 - 5.33]<br /><br />'
            '<h3>Information</h3><i>Links open a third-party site</i><br />'
            ' <a href="https://example.org/tests/TSH" target="_blank">Serum TSH level</a><br /></body></html>')
    assert n.html_to_text(html) == (
        "Result type: Pathology\n"
        "Result: Satisfactory\n\n"
        "Specimen\nSpecimen Type: Blood\nSerum TSH level 0.68 mu/L [0.38 - 5.33]\n\n"
        "Information\nLinks open a third-party site\n"
        "Serum TSH level (https://example.org/tests/TSH)")


def test_plain_text_passes_through_and_empty_is_empty():
    assert n.html_to_text("Already plain\ntext") == "Already plain\ntext"
    assert n.html_to_text(None) == ""
    assert n.html_to_text("") == ""


def test_script_and_style_content_is_dropped():
    assert n.html_to_text("<style>p{}</style><script>alert(1)</script><p>Hello</p>") == "Hello"


def test_documents_fall_back_to_the_type_for_a_name():
    out = n.documents([{"documentIdentifier": "d", "name": None, "term": None, "type": "Letter"}])
    assert out[0]["name"] == "Letter"


def test_messages_are_listed_newest_first_and_removed_ones_dropped():
    out = n.messages({"messages": [
        {"id": "m1", "sender": "GP SURGERY", "sentTime": "2026-12-10T09:00:00Z", "body": "Old", "read": True, "flagged": False, "removed": False},
        {"id": "m2", "sender": "HOSPITAL", "sentTime": "2026-12-12T09:00:00Z", "body": "New", "read": False, "flagged": True, "removed": False},
        {"id": "m3", "sender": "X", "sentTime": "2026-12-13T09:00:00Z", "body": "Gone", "read": False, "flagged": False, "removed": True},
    ]})
    assert [m["id"] for m in out] == ["m2", "m1"]
    assert out[0] == {"id": "m2", "source": "NHS App", "kind": "message", "sender": "HOSPITAL", "date": "2026-12-12T09:00:00Z",
                      "title": None, "text": "New", "files": []}
    assert n.messages(None) == [] and n.messages({}) == []


def test_hospital_appointments_attachments_and_status_are_flattened():
    out = n.hospital({
        "upcomingAppointments": [{"id": "h1", "dateTime": "2027-02-01T10:00:00", "status": "booked", "location": "Ward 3",
                                  "specialty": "Cardiology", "provider": "Example NHS Trust", "actionRequired": False}],
        "historicalAppointments": [{"id": "h2", "dateTime": "2026-11-01T10:00:00", "status": "cancelled", "location": "Clinic",
                                    "specialty": "Sleep medicine", "provider": "Example NHS Trust", "actionRequired": False}],
        "attachments": [{"id": "a1", "type": "document", "status": "unread", "description": "Clinic letter",
                         "startDateTime": "2026-12-01T00:00:00", "organisation": "Example NHS Trust", "actionRequired": True}],
    })
    assert out["upcoming"][0] == {"id": "h1", "start": "2027-02-01T10:00:00", "end": None, "title": "Cardiology",
                                  "session": "Example NHS Trust", "location": "Ward 3", "source": "hospital",
                                  "status": "booked", "action_required": False}
    assert out["past"][0]["status"] == "cancelled" and out["past"][0]["title"] == "Sleep medicine"
    assert out["attachments"] == [{"id": "a1", "type": "document", "description": "Clinic letter",
                                   "date": "2026-12-01T00:00:00", "organisation": "Example NHS Trust", "action_required": True}]
    assert n.hospital(None) == {"upcoming": [], "past": [], "attachments": []}


def test_hospital_and_gp_appointments_merge_newest_first():
    gp = {"upcoming": [{"start": "2027-01-05T09:00:00", "title": "GP"}], "past": [{"start": "2026-12-14T12:00:00", "title": "GP past"}]}
    hosp = {"upcoming": [{"start": "2027-01-02T09:00:00", "title": "Hosp"}], "past": [{"start": "2026-12-20T12:00:00", "title": "Hosp past"}], "attachments": []}
    out = n.merge_appointments(gp, hosp)
    assert [a["title"] for a in out["upcoming"]] == ["Hosp", "GP"]          # soonest first
    assert [a["title"] for a in out["past"]] == ["Hosp past", "GP past"]    # most recent first


def test_actions_documents_needing_a_response_and_cancelled_appointments():
    from datetime import date
    hospital = {"attachments": [{"id": "a1", "type": "document", "status": "unread", "description": "Clinic letter", "action_required": True},
                                {"id": "a2", "type": "document", "status": "read", "description": "Old", "action_required": False}],
                "upcoming": [],
                "past": [{"id": "h2", "start": "2026-11-20T10:00:00", "title": "Sleep medicine", "status": "cancelled"},
                         {"id": "h3", "start": "2026-11-21T10:00:00", "title": "Dental", "status": "fulfilled"},
                         {"id": "h4", "start": "2025-01-01T10:00:00", "title": "Ancient", "status": "cancelled"}]}
    items = n.actions(hospital, today=date(2026, 12, 18))
    assert [i["uid"] for i in items] == ["rebook-h2", "document-a1"]
    assert items[0]["summary"] == "Rebook: Sleep medicine (cancelled 20 Nov 2026)"
    assert items[1]["summary"] == "Hospital document: Clinic letter"


def test_a_cancelled_appointment_that_has_been_rebooked_is_not_an_action():
    from datetime import date
    hospital = {"attachments": [], "upcoming": [{"id": "u", "start": "2027-01-10T10:00:00", "title": "Sleep medicine", "status": "booked"}],
                "past": [{"id": "h2", "start": "2026-11-20T10:00:00", "title": "Sleep medicine", "status": "cancelled"}]}
    assert n.actions(hospital, today=date(2026, 12, 18)) == []


def test_course_status_and_last_issue_date_are_read_from_the_details_text():
    details = "28 tablet - ONE tablet to be taken ONCE a day Last Issued: 24 Nov 2026 Last requested 24 Nov 26, status Issued"
    c = n.courses({"courses": [{"id": "c1", "name": "Medicine", "details": details, "lastIssueDate": None}]})[0]
    assert c["status"] == "Issued" and c["last_issued"] == "2026-11-24"
    other = n.courses({"courses": [{"id": "c2", "name": "M", "details": "Requested on 1 Dec 26, status Requested"}]})[0]
    assert other["status"] == "Requested" and other["last_issued"] is None




def test_height_weight_and_bmi_are_read_from_gp_event_entries_newest_first():
    record = {"tppDcrEvents": {"data": [
        {"date": "2026-09-28T10:11:55+00:00", "eventItems": [
            "Coded entry - O/E - height (229..) 1.71 m (\u2248 5 ' 7 \")",
            "Coded entry - O/E - weight (22A..) 98 Kg (\u2248 15 st 6 lb)",
            "Coded entry - Body mass index - observation (22K..) 33.51 Kg/m\u00b2"]},
        {"date": "2026-06-01T09:00:00+00:00", "eventItems": [
            "Coded entry - O/E - weight (22A..) 110 Kg (\u2248 17 st 5 lb)",
            "Coded entry - Body mass index - observation (22K..) 37.62 Kg/m\u00b2",
            "Coded entry - Weight loss advised (XM1Xl)"]},
        {"date": "2026-05-01T09:00:00+00:00", "eventItems": ["Coded entry - Something else (X1)"]},
    ]}}
    out = n.measurements(record)
    assert out["height_m"] == [{"date": "2026-09-28T10:11:55+00:00", "value": 1.71}]
    assert out["weight_kg"] == [{"date": "2026-09-28T10:11:55+00:00", "value": 98.0}, {"date": "2026-06-01T09:00:00+00:00", "value": 110.0}]
    assert out["bmi"][0] == {"date": "2026-09-28T10:11:55+00:00", "value": 33.51} and out["bmi"][1]["value"] == 37.62


def test_measurements_tolerate_a_record_without_events():
    assert n.measurements({}) == {"height_m": [], "weight_kg": [], "bmi": [], "bp": []}
    assert n.measurements({"tppDcrEvents": {"data": [{"date": "d", "eventItems": [None, 5]}]}}) == {"height_m": [], "weight_kg": [], "bmi": [], "bp": []}



_LONDON = ZoneInfo("Europe/London")
_NO_HOSP = {"attachments": [], "upcoming": [], "past": []}


def _meds():
    return {"current": [{"date": "2026-11-24", "name": "Dapagliflozin 10mg tablets - 28 tablet - ONE a day", "details": [], "type": "repeat"}],
            "acute": [{"date": "2026-12-16", "name": "Ferrous sulfate 200mg tablets - 84 tablet - ONE a day", "details": [], "type": "course"},
                      {"date": "2026-06-24", "name": "Phenoxymethylpenicillin 250mg tablets - 80 tablet", "details": [], "type": "course"}],
            "past": []}


def test_only_repeat_medicines_and_recent_courses_are_current_older_courses_are_past():
    cur = n.current_medicines(_meds(), today=_date(2026, 12, 18))
    assert [m["name"].split(" - ")[0] for m in cur] == ["Ferrous sulfate 200mg tablets", "Dapagliflozin 10mg tablets"]
    past = n.past_medicines(_meds(), today=_date(2026, 12, 18))
    assert [m["name"].split(" - ")[0] for m in past] == ["Phenoxymethylpenicillin 250mg tablets"]


def test_a_medicine_issued_in_the_last_two_weeks_is_a_collect_reminder_that_expires():
    items = n.actions(_NO_HOSP, today=_date(2026, 12, 18), medications=_meds())
    assert [i["uid"] for i in items] == ["collect-2026-12-16-ferrous sulfate 200mg tablets"]
    assert items[0]["summary"] == "Collect prescription: Ferrous sulfate 200mg tablets (issued 16 Dec 2026)"
    assert n.actions(_NO_HOSP, today=_date(2027, 1, 20), medications=_meds()) == []


def test_a_cancelled_appointment_is_not_an_action_if_a_later_one_was_attended():
    hosp = {"attachments": [], "upcoming": [],
            "past": [{"id": "h1", "start": "2026-09-07T10:00:00+00:00", "title": "ENT", "status": "fulfilled"},
                     {"id": "h2", "start": "2026-08-28T08:30:00+00:00", "title": "ENT", "status": "cancelled"}]}
    assert n.actions(hosp, today=_date(2026, 9, 20)) == []


def test_reminder_messages_are_parsed_with_their_local_time():
    msgs = [{"id": "m1", "date": "2026-12-11T10:00:00Z", "text": "Dear Mr X, This is a reminder of your appointment which is booked for Fri 18 Dec at 9:35am at Example Health Centre. If this..."},
            {"id": "m2", "date": "2026-12-11T10:00:00Z", "text": "Thank you for attending"},
            {"id": "m3", "date": "2026-12-07T10:00:00Z", "text": "booked for Mon 14 Dec at 12:05pm at Example Health Centre."}]
    out = n.reminders(msgs, tz=_LONDON)
    assert out == [{"id": "m1", "start": _dt(2026, 12, 18, 9, 35, tzinfo=_LONDON), "location": "Example Health Centre"},
                   {"id": "m3", "start": _dt(2026, 12, 14, 12, 5, tzinfo=_LONDON), "location": "Example Health Centre"}]


def test_a_reminder_with_no_matching_appointment_is_shown_as_cancelled():
    rem = [{"id": "m1", "start": _dt(2026, 12, 18, 9, 35, tzinfo=_LONDON), "location": "Example Health Centre"},
           {"id": "m3", "start": _dt(2026, 12, 14, 12, 5, tzinfo=_LONDON), "location": "Example Health Centre"}]
    appts = {"upcoming": [], "past": [{"start": "2026-12-14T12:05:00+00:00", "title": "Nurse", "source": "gp"}]}
    out = n.unlisted_appointments(rem, appts, tz=_LONDON)
    assert [a["id"] for a in out] == ["reminder-m1"]
    a = out[0]
    assert a["status"] == "cancelled" and a["source"] == "reminder" and a["title"] == "GP appointment"
    assert a["start"] == "2026-12-18T09:35:00+00:00" and a["location"] == "Example Health Centre"


def test_summer_times_are_matched_in_local_time_not_utc():
    rem = [{"id": "m1", "start": _dt(2026, 7, 10, 14, 20, tzinfo=_LONDON), "location": "L"}]
    appts = {"upcoming": [], "past": [{"start": "2026-07-10T13:20:00+00:00", "title": "GP", "source": "gp"}]}  # 14:20 BST
    assert n.unlisted_appointments(rem, appts, tz=_LONDON) == []


def test_a_cancelled_gp_appointment_that_is_today_or_later_needs_rebooking():
    unlisted = [{"id": "reminder-m1", "start": "2026-12-18T09:35:00+00:00", "title": "GP appointment", "status": "cancelled", "source": "reminder"},
                {"id": "reminder-m0", "start": "2026-12-01T09:35:00+00:00", "title": "GP appointment", "status": "cancelled", "source": "reminder"}]
    items = n.actions(_NO_HOSP, today=_date(2026, 12, 18), unlisted=unlisted)
    assert [i["uid"] for i in items] == ["rebook-reminder-m1"]
    assert items[0]["summary"] == "Rebook: GP appointment on Fri 18 Dec at 09:35 (no longer in your NHS App appointments)"


def test_unlisted_appointments_go_in_upcoming_or_past_by_time():
    appts = {"upcoming": [{"start": "2026-12-20T10:00:00+00:00", "title": "Booked"}], "past": []}
    unlisted = [{"start": "2026-12-18T09:35:00+00:00", "title": "Later today"}, {"start": "2026-12-01T09:35:00+00:00", "title": "Earlier"}]
    out = n.with_unlisted(appts, unlisted, now=_dt(2026, 12, 18, 7, 0, tzinfo=_LONDON))
    assert [a["title"] for a in out["upcoming"]] == ["Later today", "Booked"]
    assert [a["title"] for a in out["past"]] == ["Earlier"]


def test_dismissed_actions_are_hidden_and_forgotten_once_they_no_longer_apply():
    acts = [{"uid": "collect-x", "summary": "a"}, {"uid": "rebook-y", "summary": "b"}, {"uid": "message-1", "summary": "c"}]
    assert [a["uid"] for a in n.without_dismissed(acts, {"rebook-y"})] == ["collect-x", "message-1"]
    # a dismissed item that is no longer raised (it was resolved) is dropped from the dismissed set
    assert n.still_dismissed({"rebook-y", "gone-z"}, acts) == {"rebook-y"}


def test_blood_pressure_readings_pair_systolic_and_diastolic_from_the_same_visit():
    record = {"tppDcrEvents": {"data": [
        {"date": "2026-09-28T10:11:55+00:00", "eventItems": [
            "Coded entry - O/E - Diastolic BP reading (246A.) 73 mmHg",
            "Coded entry - O/E - Systolic BP reading (2469.) 126 mmHg; O/E - blood pressure reading ; Interpretation: Within normal range",
            "Blood pressure - 126 / 73 mmHg O/E - blood pressure reading"]},
        {"date": "2026-04-27T09:00:00+00:00", "eventItems": [
            "Coded entry - O/E - Systolic BP reading (2469.) 139 mmHg", "Coded entry - O/E - Diastolic BP reading (246A.) 90 mmHg"]},
        {"date": "2026-01-01T09:00:00+00:00", "eventItems": ["Coded entry - O/E - Systolic BP reading (2469.) 120 mmHg"]},  # no diastolic: not a reading
    ]}}
    out = n.measurements(record)["bp"]
    assert out == [{"date": "2026-09-28T10:11:55+00:00", "systolic": 126, "diastolic": 73},
                   {"date": "2026-04-27T09:00:00+00:00", "systolic": 139, "diastolic": 90}]
    assert n.measurements({})["bp"] == []


def _events():
    return {"tppDcrEvents": {"data": [
        {"date": "2026-12-14T10:00:00+00:00", "eventItems": [
            "Coded entry - Haemoglobin A1c level - IFCC standardised (XaPbt) 36 mmol/mol [20 - 41]",
            "Coded entry - Serum ferritin level (XE24r) 29 ng/ml [30 - 336] - Below low reference limit",
            "Coded entry - Serum triglyceride levels (XE2q9) 1.89 mmol/L [0 - 1.69] - Above high reference limit",
            "Coded entry - Serum alanine aminotransferase level (XaLJx) 34 iu/L [< 50]",
            "Coded entry - Calculated LDL cholesterol level (XaIp4) 2.7 mmol/L; Please note new LDL calculated from 17/09/2025.",
            "Coded entry - Blood film microscopy (X77bL)",                       # no value: skipped
            "Coded entry - O/E - height (229..) 1.71 m",                          # handled as a measurement, not a test
            "Coded entry - Body mass index - observation (22K..) 33.51 Kg/m²"]},
        {"date": "2026-06-03T10:00:00+00:00", "eventItems": [
            "Coded entry - Haemoglobin A1c level - IFCC standardised (XaPbt) 62 mmol/mol [20 - 41] - Above high reference limit"]},
        {"date": "2026-01-10T10:00:00+00:00", "eventItems": [
            "Coded entry - Haemoglobin A1c level - IFCC standardised (XaPbt) 58 mmol/mol [20 - 41] - Above high reference limit"]},
    ]}}


def test_test_values_are_read_with_unit_range_flag_and_earlier_values():
    out = {v["name"]: v for v in n.test_values(_events())}
    h = out["Haemoglobin A1c level - IFCC standardised"]
    assert (h["value"], h["unit"], h["range"], h["flag"], h["date"][:10]) == (36.0, "mmol/mol", "20 - 41", None, "2026-12-14")
    assert h["previous"] == [{"date": "2026-06-03T10:00:00+00:00", "value": 62.0}, {"date": "2026-01-10T10:00:00+00:00", "value": 58.0}]
    assert out["Serum ferritin level"]["flag"] == "low" and out["Serum ferritin level"]["range"] == "30 - 336"
    assert out["Serum triglyceride levels"]["flag"] == "high"
    assert out["Serum alanine aminotransferase level"]["range"] == "< 50" and out["Serum alanine aminotransferase level"]["flag"] is None
    assert out["Calculated LDL cholesterol level"]["value"] == 2.7 and out["Calculated LDL cholesterol level"]["range"] is None


def test_test_values_leave_out_measurements_and_entries_without_a_number():
    names = [v["name"] for v in n.test_values(_events())]
    assert not any("height" in x or "Body mass" in x or "film" in x for x in names)


def test_abnormal_test_values_come_first_then_alphabetical():
    names = [v["name"] for v in n.test_values(_events())]
    assert names[:2] == ["Serum ferritin level", "Serum triglyceride levels"]
    assert names[2:] == sorted(names[2:])
    assert n.test_values({}) == []


def test_message_paging_moves_on_by_the_number_received_until_nhs_says_there_are_no_more():
    from custom_components.nhs_records.nhs_client import next_message_index

    assert next_message_index(0, {"canLoadMore": True, "messages": [{}, {}, {}]}) == 3
    assert next_message_index(3, {"canLoadMore": True, "messages": [{}]}) == 4
    assert next_message_index(4, {"canLoadMore": False, "messages": [{}]}) is None
    assert next_message_index(4, {"canLoadMore": True, "messages": []}) is None  # never loop on an empty page
    assert next_message_index(0, {"messages": [{}]}) is None


def _message(uid, source, text, date="2026-03-03T09:00:00Z", files=()):
    return {"id": uid, "source": source, "kind": "message", "sender": "S", "date": date, "title": None, "text": text, "files": list(files)}


def test_a_message_that_came_by_two_routes_is_shown_once():
    out = n.merge_messages([[_message("1", "NHS App", "Please book: https://a.example/1")],
                            [_message("accurx-9", "Accurx", "Please book: https://b.example/2", "2026-03-02T23:00:00Z"),
                             _message("accurx-8", "Accurx", "Please book:", "2026-01-01T09:00:00Z")]])
    assert [(m["id"], m["also"]) for m in out] == [("1", ["accurx-9"]), ("accurx-8", [])]


def test_a_message_body_includes_its_attachments():
    m = _message("1", "Accurx", "See attached", files=[{"id": "f1", "name": "plan.docx"}, {"id": "f2", "name": "scan.png"}])
    out = n.with_files(m, {"f1": {"text": "Eat well", "ocr": True}})
    assert out["body"] == ("See attached\n\n[Attachment: plan.docx]\nEat well\n\n"
                           "[Attachment: scan.png]\nThis attachment cannot be shown as text here.")
    assert out["ocr"] and n.with_files(_message("2", "DrDoctor", None, files=[{"id": "f3", "name": None}]), {})["body"] is None


def test_gp_visits_show_who_where_and_what_without_clinical_codes():
    record = {"tppDcrEvents": {"data": [
        {"date": "2026-01-01T09:00:00+00:00", "doneBy": "", "location": None, "eventItems": ["No dash here"]},
        {"date": "2026-02-02T09:25:00+00:00", "doneBy": "Mr A Nurse (Nurse Access Role) ", "location": "Example Practice (General Practice)",
         "eventItems": ["Coded entry - Weight loss advised (XM1Xl)", "Note - Feels well (daily) - no concerns", None, "Coded entry - "]},
        {"date": "2026-03-03T09:00:00+00:00", "eventItems": []}]}}
    first, second = n.visits(record)
    assert first == {"date": "2026-02-02T09:25:00+00:00", "by": "Mr A Nurse", "role": "Nurse", "location": "Example Practice",
                     "entries": [{"type": "Coded entry", "text": "Weight loss advised"}, {"type": "Note", "text": "Feels well (daily) - no concerns"}]}
    assert (second["by"], second["role"], second["location"]) == (None, None, None)
    assert second["entries"] == [{"type": "Note", "text": "No dash here"}]
    assert n.visits({}) == n.visits(None) == []
