from custom_components.nhs_records.config_flow import reauth_data
from custom_components.nhs_records.const import CONF_PASSWORD


def test_reauth_keeps_the_stored_password_when_the_field_is_left_blank():
    stored = {"email": "a@example.com", CONF_PASSWORD: "old"}
    assert reauth_data(stored, None)[CONF_PASSWORD] == "old"
    assert reauth_data(stored, "")[CONF_PASSWORD] == "old"
    assert reauth_data(stored, "   ")[CONF_PASSWORD] == "old"


def test_reauth_uses_a_new_password_when_one_is_typed():
    stored = {"email": "a@example.com", CONF_PASSWORD: "old"}
    out = reauth_data(stored, "new pass")
    assert out[CONF_PASSWORD] == "new pass" and out["email"] == "a@example.com"
    assert stored[CONF_PASSWORD] == "old"  # the entry's own data is not changed in place
