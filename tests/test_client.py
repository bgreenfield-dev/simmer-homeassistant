"""The client against a stand-in Simmer, without Home Assistant."""

from __future__ import annotations

import asyncio
import sys
import types  # noqa: E402
from pathlib import Path

import aiohttp
import pytest
from aiohttp.test_utils import TestServer

sys.path.insert(0, str(Path(__file__).resolve().parent))

# client.py imports .const; load the two as a package without running __init__.py, which
# needs Home Assistant.
_pkg = types.ModuleType("simmer_pkg")
_pkg.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components" / "simmer")]
sys.modules["simmer_pkg"] = _pkg

from fake_simmer import CODE, TOKEN, FakeSimmer  # noqa: E402
from simmer_pkg.client import (  # noqa: E402
    SimmerAuthError,
    SimmerClient,
    SimmerError,
    SimmerNoEvents,
    clean_code,
    clean_url,
    meals_of,
    pair,
    titles,
)


@pytest.fixture
async def simmer():
    fake = FakeSimmer()
    server = TestServer(fake.app)
    await server.start_server()
    fake.url = str(server.make_url("")).rstrip("/")
    async with aiohttp.ClientSession() as session:
        fake.session = session
        yield fake
    await server.close()


def test_cleans_what_people_type() -> None:
    assert clean_url(" https://simmer.example.com/ ") == "https://simmer.example.com"
    assert clean_code(" abcd-2345 ") == "ABCD2345"
    with pytest.raises(SimmerError):
        clean_url("simmer.example.com")


async def test_pairs_with_a_code(simmer) -> None:
    paired = await pair(simmer.session, simmer.url, "abcd-2345")
    assert paired["token"] == TOKEN
    assert paired["household"]["name"] == "Home"
    with pytest.raises(SimmerAuthError):
        await pair(simmer.session, simmer.url, "WRONG")


async def test_unreachable_is_not_a_bad_code() -> None:
    async with aiohttp.ClientSession() as session:
        with pytest.raises(SimmerError) as err:
            await pair(session, "http://127.0.0.1:9", CODE)
    assert not isinstance(err.value, SimmerAuthError)


async def test_reads_state_and_meals(simmer) -> None:
    client = SimmerClient(simmer.session, simmer.url, TOKEN)
    state = await client.state()
    assert titles(meals_of(state["today"], "dinner")) == "Chicken tikka"
    assert titles(meals_of(state["tomorrow"], "dinner")) is None
    meals = await client.meals("2026-12-14", "2026-12-20")
    assert [m["id"] for m in meals] == [41, 42]
    assert simmer.calls[-1][2] == {"start": "2026-12-14", "end": "2026-12-20"}


async def test_a_revoked_token_is_an_auth_error(simmer) -> None:
    with pytest.raises(SimmerAuthError):
        await SimmerClient(simmer.session, simmer.url, "smr_ha_old").state()


async def test_writes_say_who(simmer) -> None:
    client = SimmerClient(simmer.session, simmer.url, TOKEN)
    await client.add_grocery_item("Milk", "ha-user-1")
    await client.import_recipe("https://example.com/r")
    assert simmer.calls == [
        ("POST", "/grocery/items", {"text": "Milk"}, "ha-user-1"),
        ("POST", "/recipes/import", {"url": "https://example.com/r"}, None),
    ]


async def test_clears_meals_and_registers_the_webhook(simmer) -> None:
    client = SimmerClient(simmer.session, simmer.url, TOKEN)
    await client.clear_meal("2026-12-15", "dinner", "ha-user-1")
    await client.register_webhook("abc123")
    await client.drop_webhook()
    assert simmer.calls == [
        ("DELETE", "/meals", {"date": "2026-12-15", "meal_type": "dinner"}, "ha-user-1"),
        ("PUT", "/notifications", {"webhook_id": "abc123"}, None),
        ("DELETE", "/notifications", None, None),
    ]


async def test_follows_live_events(simmer) -> None:
    client = SimmerClient(simmer.session, simmer.url, TOKEN)
    await simmer.events.put(("list_ready", {"list_id": 3, "name": "This week"}))
    stream = client.events()
    name, data = await asyncio.wait_for(anext(stream), 5)
    assert (name, data) == ("list_ready", {"list_id": 3, "name": "This week"})
    await stream.aclose()


async def test_no_event_stream_means_polling(simmer) -> None:
    simmer.with_events = False
    with pytest.raises(SimmerNoEvents):
        async for _ in SimmerClient(simmer.session, simmer.url, TOKEN).events():
            pass
