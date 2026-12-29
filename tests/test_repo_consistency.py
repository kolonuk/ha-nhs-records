"""Checks on the repository's own files: metadata, translations, services, icon, and no personal data.

These catch the mistakes that slip past unit tests of the code, such as a message the setup flow can show
but that has no text, or a service that was added without its description.
"""
import ast
import json
import re
import struct
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "nhs_records"


def load(name: str):
    return json.loads((INTEGRATION / name).read_text())


# ---------------------------------------------------------------- metadata
def test_manifest_has_what_home_assistant_and_hacs_need():
    m = load("manifest.json")
    for key in ("domain", "name", "version", "documentation", "issue_tracker", "config_flow", "iot_class", "integration_type"):
        assert key in m, key
    assert m["domain"] == INTEGRATION.name
    assert re.fullmatch(r"\d+\.\d{2}", m["version"]), f"version {m['version']!r} should look like 0.07 or 1.00"
    assert list(m) == ["domain", "name"] + sorted(k for k in m if k not in ("domain", "name")), "manifest keys must be sorted (hassfest)"


def test_hacs_json_is_valid_and_names_a_minimum_home_assistant():
    h = json.loads((ROOT / "hacs.json").read_text())
    assert h["name"] and re.fullmatch(r"\d{4}\.\d{1,2}\.\d+", h["homeassistant"])


def test_brand_icon_is_a_256_pixel_png():
    data = (INTEGRATION / "brand" / "icon.png").read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (256, 256)


# ------------------------------------------------------------ translations
def _flow_keys():
    """Every error key, abort reason and form step the config flow can produce, found in its source."""
    tree = ast.parse((INTEGRATION / "config_flow.py").read_text())
    errors, aborts, steps = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Subscript) and ast.unparse(t) == "errors['base']" for t in node.targets):
            errors |= {c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple) and len(node.value.elts) == 2:
            second = node.value.elts[1]
            if isinstance(second, ast.Constant) and isinstance(second.value, str):
                errors.add(second.value)
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "async_abort":
            aborts |= {k.value.value for k in node.keywords if k.arg == "reason" and isinstance(k.value, ast.Constant)}
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "async_show_form":
            steps |= {k.value.value for k in node.keywords if k.arg == "step_id" and isinstance(k.value, ast.Constant)}
    return errors, aborts | {"already_configured", "reauth_successful"}, steps


def test_every_error_abort_and_step_the_flow_can_show_has_text():
    errors, aborts, steps = _flow_keys()
    t = load("translations/en.json")
    assert errors, "found no error keys: has the flow been restructured?"
    assert errors <= set(t["config"]["error"]), f"missing error text: {errors - set(t['config']['error'])}"
    assert aborts <= set(t["config"]["abort"]), f"missing abort text: {aborts - set(t['config']['abort'])}"
    known_steps = set(t["config"]["step"]) | set(t["options"]["step"])
    assert steps <= known_steps, f"steps without text: {steps - known_steps}"


def test_translation_file_has_no_empty_text():
    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                yield from walk(v, f"{path}.{k}")
        else:
            yield path, o

    empty = [p for p, v in walk(load("translations/en.json")) if not str(v).strip()]
    assert not empty, empty


def test_every_service_is_registered_documented_and_translated():
    declared = set(yaml.safe_load((INTEGRATION / "services.yaml").read_text()))
    source = (INTEGRATION / "__init__.py").read_text()
    registered = set(re.findall(r'async_register\(DOMAIN, "(\w+)"', source))
    translated = set(load("translations/en.json").get("services", {}))
    assert declared == registered == translated, (declared, registered, translated)


def test_options_fields_have_labels_and_descriptions():
    step = load("translations/en.json")["options"]["step"]["init"]
    for field in re.findall(r'(?:Required|Optional)\((CONF_\w+)', (INTEGRATION / "config_flow.py").read_text().split("class NhsRecordsOptionsFlow")[1]):
        key = re.search(rf'{field} = "(\w+)"', (INTEGRATION / "const.py").read_text()).group(1)
        if key in step["sections"]:
            assert step["sections"][key]["name"]
            continue
        texts = [step, *step["sections"].values()]
        assert any(key in t["data"] and key in t["data_description"] for t in texts), f"options field {key} needs a label and a description"


# -------------------------------------------------------- personal data
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".superpowers", ".ruff_cache"}
_TEXT = {".py", ".md", ".json", ".yaml", ".yml", ".js", ".toml", ".sh", ".txt", ".ini", ".cfg"}
# Walk the files rather than ask git, because the test container has no git.
TRACKED = sorted(str(p.relative_to(ROOT)) for p in ROOT.rglob("*")
                 if p.is_file() and p.suffix in _TEXT and not (set(p.relative_to(ROOT).parts) & _SKIP_DIRS))
SAFE_EMAIL_DOMAINS = {"example.com", "example.org", "example.invalid", "users.noreply.github.com", "b.c", "x.y", "noreply.github.com"}


def test_the_personal_data_scan_really_looks_at_the_files():
    assert len(TRACKED) > 20 and "README.md" in TRACKED and "custom_components/nhs_records/coordinator.py" in TRACKED


@pytest.mark.parametrize("path", TRACKED)
def test_no_personal_data_in_tracked_files(path):
    """A health-data project must never carry real emails, NHS numbers, phone numbers or home network addresses."""
    text = (ROOT / path).read_text(errors="ignore")
    for email in re.findall(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", text):
        assert email.lower() in SAFE_EMAIL_DOMAINS, f"{path}: email at {email}"
    assert not re.search(r"(?<!\d)\d{3}[ -]\d{3}[ -]\d{4}(?!\d)", text), f"{path}: looks like an NHS number"
    assert not re.search(r"\+44\s?\d{9,10}", text), f"{path}: looks like a phone number"
    assert not re.search(r"\b192\.168\.\d+\.\d+\b", text), f"{path}: a home network address"


def test_text_state_sensors_declare_no_unit():
    """Home Assistant refuses a unit on a sensor whose state is text such as "126/73"."""
    from custom_components.nhs_records.sensor import BloodPressureRecordSensor

    assert "_attr_native_unit_of_measurement" not in vars(BloodPressureRecordSensor)
