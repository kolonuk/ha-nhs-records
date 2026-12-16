import json
import urllib.parse
from pathlib import Path

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations):
    yield


def load_fixture_json(name):
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def my_record():
    return load_fixture_json("my_record.json")


def make_state(csrf="CSRF-TOKEN", patient_id="PATIENT-SESSION-ID"):
    """Storage state shaped like Playwright's, with the nhso.session JSON cookie."""
    session = urllib.parse.quote(json.dumps({"csrfToken": csrf, "patientSessionId": patient_id}))
    cookies = [
        {"name": "NHSO-Session-Id", "value": "SESSID", "domain": ".nhsapp.service.nhs.uk", "path": "/"},
        {"name": "nhso.session", "value": session, "domain": "www.nhsapp.service.nhs.uk", "path": "/"},
        {"name": "remember_my_device", "value": "DEVICE", "domain": ".login.nhs.uk", "path": "/"},
    ]
    return {"cookies": cookies, "origins": []}


@pytest.fixture
def state():
    return make_state()
