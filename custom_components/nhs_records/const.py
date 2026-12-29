"""Constants for the NHS Records integration."""

DOMAIN = "nhs_records"

CONF_PERSON = "person"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_DEVICE = "device_cookie"
CONF_INTERVAL_HOURS = "interval_hours"
CONF_AI_ENTITY = "ai_entity"
CONF_EXTRA_ENTITIES = "extra_entities"
CONF_AI_SCHEDULE = "ai_schedule"
SCHEDULE_OFF = "off"
SCHEDULE_CHANGED = "changed"
SCHEDULE_DAILY = "daily"
CONF_THIRD_PARTY = "third_party"
CONF_DRDOCTOR = "drdoctor"
CONF_ACCURX = "accurx"

DEFAULT_INTERVAL_HOURS = 24
MIN_INTERVAL_HOURS = 1
MAX_INTERVAL_HOURS = 168
