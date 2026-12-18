from custom_components.nhs_records import normalise as n


def test_appointments_split_into_upcoming_and_past_with_clean_fields():
    out = n.appointments({
        "upcomingAppointments": [{"id": "u1", "startTime": "2027-01-05T09:30:00", "endTime": "2027-01-05T09:40:00",
                                  "location": "Main Surgery", "type": "Dr A - Review", "sessionName": "Review",
                                  "channel": 0, "telephoneNumber": None, "clinicians": []}],
        "pastAppointments": [{"id": "p1", "startTime": "2026-12-14T12:05:00", "endTime": None, "type": "Nurse - Blood Test"}],
    })
    assert out["upcoming"] == [{"id": "u1", "start": "2027-01-05T09:30:00", "end": "2027-01-05T09:40:00",
                                "title": "Dr A - Review", "session": "Review", "location": "Main Surgery"}]
    assert out["past"][0]["id"] == "p1" and out["past"][0]["end"] is None and out["past"][0]["location"] is None


def test_appointments_tolerates_missing_sections():
    assert n.appointments({}) == {"upcoming": [], "past": []}
    assert n.appointments(None) == {"upcoming": [], "past": []}


def test_courses_keep_only_what_is_shown():
    out = n.courses({"courses": [{"id": "c1", "name": "Medicine 5mg", "details": "One daily", "lastIssueDate": "2026-11-01",
                                  "nextIssueDate": None, "lastRequested": None, "requestable": True, "other": "x"}]})
    assert out == [{"id": "c1", "name": "Medicine 5mg", "details": "One daily", "last_issued": "2026-11-01",
                    "next_issue": None, "last_requested": None, "requestable": True}]
    assert n.courses(None) == []


def test_medications_flatten_nested_line_items():
    raw = {"acuteMedications": [{"date": "2026-10-01", "lineItems": [{"text": "Amoxicillin", "lineItems": [{"text": "7 days"}]}]}],
           "currentRepeatMedications": [{"date": "2026-11-02", "lineItems": [{"text": "Levothyroxine", "lineItems": []}]}],
           "discontinuedRepeatMedications": []}
    out = n.medications(raw)
    assert out["acute"] == [{"date": "2026-10-01", "name": "Amoxicillin", "details": ["7 days"]}]
    assert out["current"] == [{"date": "2026-11-02", "name": "Levothyroxine", "details": []}]
    assert out["past"] == []


def test_medications_tolerates_missing_or_empty_line_items():
    assert n.medications({"acuteMedications": [{"date": "d", "lineItems": []}]})["acute"] == [{"date": "d", "name": "Medicine", "details": []}]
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
