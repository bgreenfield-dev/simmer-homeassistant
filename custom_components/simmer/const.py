"""Constants for Simmer."""

DOMAIN = "simmer"
VERSION = "0.2.0"

CONF_URL = "url"
CONF_CODE = "code"
CONF_TOKEN = "token"
CONF_WEBHOOK_ID = "webhook_id"

PLATFORMS = ["sensor", "calendar"]

MEAL_TYPES = ("breakfast", "lunch", "dinner", "snack")

# Simmer's live events, fired on Home Assistant's bus as simmer_<name>.
EVENTS = ("meal_changed", "list_changed", "list_ready", "recipe_imported")

# How often the state is fetched when no live event says it changed.
POLL_MINUTES = 5

# Simmer's notifications, which it posts to this integration's webhook. Each goes to the
# Courier notification named in the options (default simmer_<event>); blank sends none.
NOTIFICATIONS = ("list_ready", "shopping", "ideas", "idea_decided", "plan_changed")
COURIER_PREFIX = "courier_"
