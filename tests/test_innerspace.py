import httpx
import pytest
from test_server import HOST_OWNED, call

from unifi_mcp.config import Settings
from unifi_mcp.innerspace import nearest_neighbours, to_metres
from unifi_mcp.server import create_server

PLANS = [{"id": "p1", "name": "Ground Floor", "floor_number": 0, "image_url": "/proxy/innerspace/integration/v1/assets/p1/plan.png",
          "ppm": 20, "width": 1000, "height": 600, "origin_x": 0, "origin_y": 0},
         {"id": "p2", "name": "Upstairs", "ppm": 10, "image_url": "", "origin_x": 50, "origin_y": 0}]
APS = [{"id": "a1", "name": "Lobby AP", "model": "U7 Pro", "floor_plan_id": "p1", "x": 100, "y": 100, "height": 2.7,
        "azimuth": 0, "mount": "ceiling", "status": "online"},
       {"id": "a2", "name": "Office AP", "model": "U7 Pro", "floor_plan_id": "p1", "x": 700, "y": 100, "height": 2.7,
        "azimuth": 90, "mount": "ceiling", "status": "offline"},
       {"id": "a3", "name": "Upstairs AP", "model": "U6 LR", "floor_plan_id": "p2", "x": 150, "y": 0, "status": "online"}]


class FakeInnerSpace:
    def __init__(self):
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/hosts":
            return httpx.Response(200, json={"data": [HOST_OWNED]})
        base = "/innerspace/integration/v1"
        if path.endswith(base + "/floor_plans"):
            return httpx.Response(200, json={"floor_plans": PLANS})
        if path.endswith(base + "/access_points"):
            return httpx.Response(200, json={"access_points": APS})
        if path.endswith(base + "/switches"):
            return httpx.Response(200, json={"switches": [{"id": "s1", "name": "Core", "model": "USW Pro 24", "type": "switch",
                                                            "floor_plan_id": "p1", "x": 500, "y": 300, "status": "online"}]})
        if path.endswith(base + "/inventory"):
            return httpx.Response(200, json={"devices": [{"id": "d9", "name": "Spare AP", "model": "U6+"}]})
        if path.endswith(base + "/assets/p1/plan.png"):
            return httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
        return httpx.Response(404, json={"message": f"unexpected {path}"})


@pytest.fixture
def fake():
    return FakeInnerSpace()


def server(fake):
    return create_server(Settings(sm_api_key="sm-key"), transport=httpx.MockTransport(fake))


def test_to_metres_uses_scale_and_origin():
    assert to_metres({"x": 150, "y": 20}, PLANS[1]) == {"x_m": 10.0, "y_m": 2.0}
    assert to_metres({"x": 1, "y": 1}, {"ppm": None}) is None


def test_nearest_only_same_floor():
    rows = [{"name": "a", "floor_plan_id": "p1", "x_m": 0, "y_m": 0}, {"name": "b", "floor_plan_id": "p1", "x_m": 3, "y_m": 4},
            {"name": "c", "floor_plan_id": "p2", "x_m": 0, "y_m": 0}]
    nearest_neighbours(rows, 3)
    assert rows[0]["nearest_aps"] == [{"name": "b", "distance_m": 5.0}] and rows[2]["nearest_aps"] == []


async def test_floor_plans_in_metres(fake):
    out = await call(server(fake), "innerspace_floor_plans", console="Office-UDM")
    assert out["floor_plans"][0] == {"id": "p1", "name": "Ground Floor", "floor_number": 0, "ppm": 20, "site_id": None,
                                     "width_m": 50.0, "height_m": 30.0}
    assert fake.requests[-1].url.path == "/v1/connector/consoles/AAA:1/innerspace/integration/v1/floor_plans"


async def test_device_positions(fake):
    out = await call(server(fake), "innerspace_device_positions", console="Office-UDM", floor_plan="ground")
    lobby = out["access_points"][0]
    assert lobby["x_m"] == 5.0 and lobby["floor_plan"] == "Ground Floor"
    assert lobby["nearest_aps"] == [{"name": "Office AP", "distance_m": 30.0}]
    assert [a["name"] for a in out["access_points"]] == ["Lobby AP", "Office AP"]
    assert out["switches"][0]["x_m"] == 25.0


async def test_unplaced_and_image(fake):
    srv = server(fake)
    assert (await call(srv, "innerspace_unplaced", console="Office-UDM"))["devices"][0]["name"] == "Spare AP"
    img = await srv.call_tool("innerspace_floor_plan_image", {"floor_plan": "Ground Floor", "console": "Office-UDM"})
    assert img.content[0].type == "image" and img.content[0].mime_type == "image/png"
    with pytest.raises(Exception, match="has no image"):
        await call(srv, "innerspace_floor_plan_image", floor_plan="Upstairs", console="Office-UDM")


async def test_raw_request_is_get_only_v1(fake):
    with pytest.raises(Exception, match="must start with /v1/"):
        await call(server(fake), "innerspace_api_request", path="/proxy/x", console="Office-UDM")
