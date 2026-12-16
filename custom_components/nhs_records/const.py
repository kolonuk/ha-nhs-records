"""Constants for the NHS Records integration."""

DOMAIN = "nhs_records"
API_BASE = "https://api.nhsapp.service.nhs.uk"
WEB_ORIGIN = "https://www.nhsapp.service.nhs.uk"
API_COOKIE_DOMAIN = "nhsapp.service.nhs.uk"

CONF_PERSON = "person"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_SIDECAR_URL = "sidecar_url"
CONF_STATE = "state"
CONF_INTERVAL_HOURS = "interval_hours"

DEFAULT_SIDECAR_URL = "http://nhs-login:8099"
DEFAULT_INTERVAL_HOURS = 24
MIN_INTERVAL_HOURS = 1
MAX_INTERVAL_HOURS = 168
