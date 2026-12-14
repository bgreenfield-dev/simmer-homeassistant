"""Constants for Simmer."""

DOMAIN = "simmer"
VERSION = "0.1.0"

CONF_URL = "url"
CONF_CODE = "code"
CONF_TOKEN = "token"

PLATFORMS = ["sensor", "calendar"]

MEAL_TYPES = ("breakfast", "lunch", "dinner", "snack")

# Simmer's live events, fired on Home Assistant's bus as simmer_<name>.
EVENTS = ("meal_changed", "list_changed", "list_ready", "recipe_imported")

# How often the state is fetched when no live event says it changed.
POLL_MINUTES = 5
