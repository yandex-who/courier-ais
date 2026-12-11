from __future__ import annotations

import httpx
import pytest

from app.modules.routing.osrm_client import OsrmClient


def make_client(handler) -> OsrmClient:
    transport = httpx.MockTransport(handler)
    http = httpx.AsyncClient(transport=transport)
    return OsrmClient(base_url="http://osrm:5000", client=http)


@pytest.mark.asyncio
async def test_osrm_route_is_parsed():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith("/route/v1/driving/")
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": 5000.0,
                        "duration": 900.0,
                        "legs": [{"duration": 300.0}, {"duration": 600.0}],
                        "geometry": {"coordinates": [[30.33, 59.93], [30.34, 59.94]]},
                    }
                ],
            },
        )

    client = make_client(handler)
    route = await client.get_route([(59.92, 30.32), (59.93, 30.33), (59.94, 30.34)])

    assert route is not None
    assert route.total_distance_meters == 5000.0
    assert route.total_duration_seconds == 900.0
    assert route.leg_durations_seconds == [300.0, 600.0]
    assert route.geometry == [(59.93, 30.33), (59.94, 30.34)]


@pytest.mark.asyncio
async def test_osrm_non_ok_returns_none():
    client = make_client(lambda request: httpx.Response(200, json={"code": "NoRoute", "routes": []}))

    assert await client.get_route([(59.92, 30.32), (59.93, 30.33)]) is None


@pytest.mark.asyncio
async def test_osrm_http_error_returns_none():
    client = make_client(lambda request: httpx.Response(503, text="unavailable"))

    assert await client.get_route([(59.92, 30.32), (59.93, 30.33)]) is None


@pytest.mark.asyncio
async def test_osrm_without_url_returns_none():
    client = OsrmClient(base_url="")

    assert await client.get_route([(59.92, 30.32), (59.93, 30.33)]) is None


@pytest.mark.asyncio
async def test_osrm_requires_at_least_two_points():
    client = make_client(lambda request: httpx.Response(200, json={}))

    assert await client.get_route([(59.92, 30.32)]) is None
