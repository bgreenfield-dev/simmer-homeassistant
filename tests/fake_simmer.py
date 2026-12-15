"""A stand-in Simmer that serves /api/ha as README's "What Simmer serves" describes."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from aiohttp import web

TOKEN = "smr_ha_test"
CODE = "ABCD2345"

SLOT = {
    "id": 41,
    "date": "2026-12-14",
    "meal_type": "dinner",
    "title": "Chicken tikka",
    "recipe_id": 17,
    "url": "https://simmer.example.com/recipes/17",
    "image_url": "https://simmer.example.com/img/17.webp",
    "prep_min": 15,
    "cook_min": 30,
    "servings": 4,
    "eaters": ["Sam", "Alex"],
}

STATE: dict[str, Any] = {
    "version": "0.1.0",
    "household": {"id": 1, "name": "Home", "timezone": "America/Chicago"},
    "today": {"date": "2026-12-14", "meals": [SLOT]},
    "tomorrow": {"date": "2026-12-15", "meals": []},
    "grocery": {
        "list_id": 3,
        "name": "This week",
        "open_count": 2,
        "items": [
            {"id": 9, "text": "Milk", "quantity": 2.0, "unit": "l", "aisle": "Dairy", "added_by": "Sam"},
            {"id": 10, "text": "Paper towels", "quantity": None, "unit": None, "aisle": None, "added_by": "Alex"},
        ],
    },
    "recipes": {"count": 84},
}


class FakeSimmer:
    def __init__(self, *, events: bool = True) -> None:
        self.calls: list[tuple[str, str, Any, str | None]] = []
        self.events: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
        self.with_events = events
        self.app = web.Application()
        self.app.router.add_post("/api/ha/pair", self.pair)
        self.app.router.add_get("/api/ha/state", self.state)
        self.app.router.add_get("/api/ha/meals", self.meals)
        self.app.router.add_get("/api/ha/recipes", self.recipes)
        self.app.router.add_get("/api/ha/events", self.stream)
        self.app.router.add_post("/api/ha/grocery/items", self.write)
        self.app.router.add_post("/api/ha/meals", self.write)
        self.app.router.add_post("/api/ha/recipes/import", self.write)
        self.app.router.add_delete("/api/ha/meals", self.clear)
        self.app.router.add_put("/api/ha/notifications", self.hook)
        self.app.router.add_delete("/api/ha/notifications", self.hook)

    def _auth(self, request: web.Request) -> None:
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            raise web.HTTPUnauthorized(text=json.dumps({"detail": "Bad token"}))

    async def pair(self, request: web.Request) -> web.Response:
        body = await request.json()
        if body.get("code") != CODE:
            return web.json_response({"detail": "Wrong code"}, status=401)
        return web.json_response({"token": TOKEN, "household": STATE["household"], "version": "0.1.0"})

    async def state(self, request: web.Request) -> web.Response:
        self._auth(request)
        return web.json_response(STATE)

    async def meals(self, request: web.Request) -> web.Response:
        self._auth(request)
        self.calls.append(("GET", "/meals", dict(request.query), None))
        return web.json_response({"meals": [SLOT, {**SLOT, "id": 42, "date": "2026-12-15", "meal_type": "lunch", "title": "Soup", "recipe_id": None, "prep_min": None, "cook_min": None, "eaters": []}]})

    async def recipes(self, request: web.Request) -> web.Response:
        self._auth(request)
        q = request.query.get("q", "").lower()
        every = [{"id": 17, "title": "Chicken tikka"}, {"id": 18, "title": "Chicken tikka masala"}, {"id": 20, "title": "Lentil soup"}]
        return web.json_response({"recipes": [r for r in every if q in r["title"].lower()]})

    async def write(self, request: web.Request) -> web.Response:
        self._auth(request)
        body = await request.json()
        self.calls.append(("POST", request.path.removeprefix("/api/ha"), body, request.headers.get("X-HA-User")))
        if request.path.endswith("/import"):
            return web.json_response({"job_id": 55}, status=202)
        if request.path.endswith("/meals"):
            return web.json_response({**SLOT, **body, "title": body.get("text") or "Chicken tikka"}, status=201)
        return web.json_response({"id": 11}, status=201)

    async def clear(self, request: web.Request) -> web.Response:
        self._auth(request)
        self.calls.append(("DELETE", "/meals", dict(request.query), request.headers.get("X-HA-User")))
        return web.Response(status=204)

    async def hook(self, request: web.Request) -> web.Response:
        self._auth(request)
        body = await request.json() if request.method == "PUT" else None
        self.calls.append((request.method, "/notifications", body, None))
        return web.Response(status=204)

    async def stream(self, request: web.Request) -> web.StreamResponse:
        self._auth(request)
        if not self.with_events:
            raise web.HTTPNotFound()
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b": ping\n\n")
        while True:
            name, data = await self.events.get()
            await resp.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())
