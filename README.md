# Simmer for Home Assistant

[Simmer](https://github.com/bgreenfield-dev/simmer)'s meal plan in Home Assistant: tonight's
dinner for dashboards and morning announcements, the week's meals as a calendar, how much is
left on the grocery list, and actions to add to the list, plan a meal or import a recipe from
an automation or a voice command.

Simmer is the source of truth. The grocery list stays in Simmer; Home Assistant only shows its
count and items.

## Install

1. In HACS, add this repository as a custom repository (category Integration). Install
   **Simmer**, then restart Home Assistant.
2. In Simmer, an admin opens **Settings → Home Assistant → Connect**. It shows a pairing code
   that lasts 10 minutes and a button that opens the next step in Home Assistant.
3. Enter Simmer's address (where Home Assistant reaches it, like
   `https://simmer.example.com`) and the code.

Or add it from **Settings → Devices & services → Add integration → Simmer**.

The token Home Assistant gets is listed in Simmer's settings. Revoke it there and Home
Assistant asks for a new code.

## Entities

| Entity | What it shows |
|---|---|
| `sensor.simmer_tonight` | Tonight's dinner; attributes `kind` (`recipe` or `note`), `time`, `notes`, `eaters`, `prep_min`, `cook_min`, `servings`, `url`, and its photo as the picture |
| `sensor.simmer_breakfast`, `sensor.simmer_lunch` | Today's breakfast and lunch |
| `sensor.simmer_tomorrow` | Tomorrow's dinner |
| `sensor.simmer_grocery_list` | Items left on the active list; attribute `items` |
| `calendar.simmer_meals` | Every planned meal as an all-day event |
| `sensor.simmer_recipes` | How many recipes the library holds (diagnostic) |

A meal sensor is `unknown` when nothing is planned. Two dinners on one day read
"Chicken tikka & Rice".

A morning announcement:

```yaml
action: tts.speak
target:
  entity_id: tts.home_assistant_cloud
data:
  media_player_entity_id: media_player.kitchen
  message: >
    {% if has_value('sensor.simmer_tonight') %}
      Tonight's dinner is {{ states('sensor.simmer_tonight') }}.
    {% else %}
      Nothing's planned for dinner tonight.
    {% endif %}
```

## Actions

Each records who ran it: Simmer looks up the Home Assistant user, so the item shows "added by
Sam" when Sam taps the button or asks Assist.

```yaml
action: simmer.add_grocery_item
data:
  item: Paper towels
```

```yaml
action: simmer.plan_meal
data:
  date: "2026-12-15"        # optional, today without it
  meal_type: dinner         # breakfast, lunch, dinner or snack; dinner without it
  recipe: Chicken tikka     # a recipe's title; or note: Tacos (a meal without a recipe)
  time: "18:00"             # optional
  notes: Thaw the chicken   # optional
  servings: 6               # optional
  replace: true             # optional: take the place of what that meal already has that day
```

`plan_meal` answers `{title, date, time, notes}` when asked for a response. An exact title wins;
a name that matches several recipes is refused with their titles. `text` still works as `note`'s
older name.

```yaml
action: simmer.clear_meal
data:
  date: "2026-12-15"        # optional, today without it
  meal_type: dinner         # dinner without it
```

```yaml
action: simmer.import_recipe
data:
  url: https://www.example.com/recipes/chicken-tikka
```

The import lands in Simmer as a draft to review.

## Events

When Simmer sends live events, the integration fires them on Home Assistant's bus and
refreshes at once. Without them it checks every 5 minutes.

| Event | Data |
|---|---|
| `simmer_list_ready` | `list_id`, `name` |
| `simmer_list_changed` | `list_id` |
| `simmer_meal_changed` | `date` |
| `simmer_recipe_imported` | `recipe_id`, `title` |

```yaml
triggers:
  - trigger: event
    event_type: simmer_list_ready
actions:
  - action: notify.mobile_app_sams_phone
    data:
      message: "{{ trigger.event.data.name }} is ready to shop."
```

## Notifications

Simmer posts its notifications to a webhook the integration registers when it starts. Each one
fires `simmer_notification` on the bus with `event`, `title`, `message`, `url`, `people` (who
Simmer would have told) and `subject` (who caused it). When
Courier is installed it also goes to a Courier notification, which decides who gets it:

| Simmer event | Courier notification (default) |
|---|---|
| `list_ready` | `simmer_list_ready` |
| `shopping` | `simmer_shopping` |
| `ideas` | `simmer_ideas` |
| `idea_decided` | `simmer_idea_decided` |
| `plan_changed` | `simmer_plan_changed` |

Change these under the integration's **Configure**; a blank one goes only to the bus. Courier
gets Simmer's `title`, `message` and `url`, the `subject`'s person, and everything above as the
`simmer` variable. The dinner reminder is Home Assistant's own: point it at
`sensor.simmer_tonight`.

In Simmer, each person picks **Send by** on their Notifications page: Simmer's own push, Home
Assistant, or both.

## What Simmer serves

The integration calls these routes under `/api/ha`, JSON, with `Authorization: Bearer <token>`
except `/pair`. `tests/fake_simmer.py` serves the same thing for the tests.

### Pairing

An admin presses **Connect Home Assistant** in Simmer's settings. Simmer shows a one-time code
(8 characters shown as `ABCD-2345`, alphabet without 0/O/1/I, valid 10 minutes, single use,
throttled like sign-in) and a link to `https://my.home-assistant.io/redirect/config_flow_start/?domain=simmer`.

`POST /api/ha/pair` `{ "code": "ABCD2345" }` (dash and case ignored)
→ `200 { "token": "smr_ha_…", "household": {"id": 1, "name": "Home", "timezone": "Europe/London"}, "version": "0.1.0" }`
→ `401` wrong, expired or used code.

The token is a keel `ApiTokens` row (prefix `smr_ha_`, scope `homeassistant`, owned by the admin
who made the code), listed and revocable in settings. Any `401` on later calls makes HA ask to
re-pair.

### Reading

`GET /api/ha/state`
```json
{
  "version": "0.1.0",
  "household": {"id": 1, "name": "Home", "timezone": "Europe/London"},
  "today":    {"date": "2026-12-14", "meals": [Slot]},
  "tomorrow": {"date": "2026-12-15", "meals": [Slot]},
  "grocery":  {"list_id": 3, "name": "This week", "open_count": 12,
               "items": [{"id": 9, "text": "Milk", "quantity": 2, "unit": "l", "aisle": "Dairy", "added_by": "Sam"}]},
  "recipes":  {"count": 84}
}
```
`grocery` is `null` when there is no active list. Items are the unchecked ones. This is read-only,
for a count sensor and dashboards; there is no to-do sync.

Slot:
```json
{"id": 41, "date": "2026-12-14", "meal_type": "dinner", "title": "Chicken tikka",
 "kind": "recipe", "time": "18:00", "notes": null, "recipe_id": 17, "url": "https://simmer.example.com/recipes/17", "image_url": "https://…/17.webp",
 "prep_min": 15, "cook_min": 30, "servings": 4, "eaters": ["Sam", "Alex"]}
```
`meal_type` is `breakfast`, `lunch`, `dinner` or `snack`. Notes (`kind: note`, meals without a
recipe) have `recipe_id`, `image_url`, `prep_min`, `cook_min` null and `url` pointing at the plan
day. `time` is `HH:MM` or null.

`GET /api/ha/meals?start=YYYY-MM-DD&end=YYYY-MM-DD` (end inclusive, max 62 days) → `{"meals": [Slot]}`

`GET /api/ha/recipes?q=tikka&limit=20` → `{"recipes": [{"id": 17, "title": "Chicken tikka"}]}`

### Live updates

`GET /api/ha/events` — Server-Sent Events. `event:` is one of `meal_changed`, `list_changed`,
`list_ready`, `recipe_imported`; `data:` a small JSON object (`{"list_id": 3, "name": "This week"}`,
`{"recipe_id": 17, "title": "…"}`, `{"date": "2026-12-14"}`). A `: ping` comment every 30 s.
The integration refetches `/state` after each and fires `simmer_<event>` on HA's bus. It also
polls `/state` every 5 minutes, so this route can ship after the rest.

### Writing

Each write may carry `X-HA-User: <Home Assistant user id>` (from the service call's context).
Simmer looks it up in `users.ha_user_id` to record who did it, else uses the token's owner.

- `POST /api/ha/grocery/items` `{"text": "Paper towels"}` → `201 {"id": 10}` (adds to the active list, creating one if none)
- `POST /api/ha/meals` `{"date": "2026-12-15", "meal_type": "dinner", "recipe_id": 17}` or `{"…", "text": "Pizza night"}`, optional `"time": "18:00"`, `"notes"`, `"servings"`, `"replace": true` → `201 Slot`
- `DELETE /api/ha/meals?date=2026-12-15&meal_type=dinner` → `204`
- `PUT /api/ha/notifications` `{"webhook_id": "…"}` → `204`: Simmer posts notifications to `<HA address>/api/webhook/<id>`; `DELETE` stops it
- `POST /api/ha/recipes/import` `{"url": "https://…"}` → `202 {"job_id": 55}` (lands as a draft for review)

Errors: `{"detail": "…"}` with 400/404/409/422, shown to the HA user as the service's error.

## Releases

Raising `version` in `custom_components/simmer/manifest.json` on main tags it and publishes a
release (`.github/workflows/release.yml`), which HACS offers as an update.

## Development

The client, without Home Assistant:

```
pip install aiohttp pytest pytest-asyncio
python -m pytest -q tests/test_client.py
```

The entities, actions and config flow, in Home Assistant's test harness (a separate
environment: it blocks the sockets the client tests use):

```
pip install -r requirements-test.txt
python -m pytest -q tests/ha
```
