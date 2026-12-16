from pathlib import Path

import yaml

DASH = Path(__file__).parent.parent / "dashboards" / "nhs-test-results.yaml"


def test_dashboard_parses_and_uses_the_sensor_ids_the_integration_creates():
    d = yaml.safe_load(DASH.read_text())
    text = DASH.read_text()
    assert d["views"][0]["cards"], "dashboard has at least one card"
    assert "sensor.nhs_alex_test_results" in text
    assert "sensor.nhs_alex_latest_test_result" in text
