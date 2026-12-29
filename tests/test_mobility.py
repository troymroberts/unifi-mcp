import json

import httpx
import pytest
from test_server import call

from unifi_mcp.config import Settings
from unifi_mcp.server import create_server

WS = [{"id": "ws-1", "name": "Field Team"}]
DEVICES = [{"id": "d-1", "name": "Van 1", "model": "UMR", "state": "CONNECTED", "firmware_version": "3.1.14",
            "mac_address": "00:1A:2B:3C:4D:5E"},
           {"id": "d-2", "name": "Van 2", "model": "UMR Ultra", "state": "DISCONNECTED", "firmware_version": "3.1.1",
            "mac_address": "00:1A:2B:3C:4D:5F"}]


class FakeMobility:
    def __init__(self, workspaces=WS):
        self.requests: list[httpx.Request] = []
        self.workspaces = workspaces

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "PUT":
            return httpx.Response(204)
        if path == "/v1/mobility/workspaces":
            return httpx.Response(200, json={"data": self.workspaces})
        if path == "/v1/mobility/workspaces/ws-1/admins":
            return httpx.Response(200, json={"data": [{"name": "Troy", "umr": "ADMIN"}]})
        if path == "/v1/mobility/workspaces/ws-1/devices":
            off, lim = int(request.url.params["offset"]), int(request.url.params["limit"])
            return httpx.Response(200, json={"data": DEVICES[off:off + 1], "total": 2, "offset": off, "limit": lim})
        if path == "/v1/mobility/workspaces/ws-1/devices/d-2":
            return httpx.Response(200, json={"data": {**DEVICES[1], "isp": "Digicel", "lte_signal_level": "FAIR"}})
        if path == "/v1/mobility/workspaces/ws-1/devices/d-2/clients":
            return httpx.Response(200, json={"data": [{"mac": "aa"}], "total": 1})
        return httpx.Response(404, json={"message": f"unexpected {path}"})


def server(fake, **kw):
    return create_server(Settings(sm_api_key="sm-key", **kw), transport=httpx.MockTransport(fake))


async def test_devices_follow_offset_pagination():
    fake = FakeMobility()
    out = await call(server(fake), "mobility_devices")
    assert out["workspace"] == "ws-1" and out["total"] == 2 and [d["name"] for d in out["items"]] == ["Van 1", "Van 2"]
    assert fake.requests[-1].headers["X-API-Key"] == "sm-key"


async def test_device_detail_by_mac_with_clients():
    out = await call(server(FakeMobility()), "mobility_device", device="00:1A:2B:3C:4D:5F", include_clients=True)
    assert out["device"]["isp"] == "Digicel" and out["clients"]["total"] == 1


async def test_workspaces_with_admins_and_ambiguity():
    out = await call(server(FakeMobility()), "mobility_workspaces", include_admins=True)
    assert out[0]["admins"][0]["umr"] == "ADMIN"
    two = FakeMobility([*WS, {"id": "ws-2", "name": "Office"}])
    with pytest.raises(Exception, match="several workspaces"):
        await call(server(two), "mobility_devices")


async def test_update_device_dry_run_masks_password_then_executes():
    fake = FakeMobility()
    srv = server(fake, allow_writes=True)
    args = {"device": "Van 2", "new_name": "Van Two", "lan": {"dhcp_mode": "dhcp", "dhcp_lease_time": 3600},
            "wifi_ssid": "Crew", "wifi_password": "s3cret-pass"}
    preview = await call(srv, "mobility_update_device", **args)
    assert preview["dry_run"] and "s3cret-pass" not in json.dumps(preview)
    assert [c["path"].rsplit("d-2", 1)[1] for c in preview["calls"]] == ["", "/network", "/wireless"]
    assert not [r for r in fake.requests if r.method == "PUT"]
    done = await call(srv, "mobility_update_device", confirm=True, **args)
    puts = [r for r in fake.requests if r.method == "PUT"]
    assert done["executed"] and len(puts) == 3 and json.loads(puts[2].content) == {"ssid": "Crew", "password": "s3cret-pass"}


async def test_update_device_validation_and_gating():
    fake = FakeMobility()
    assert "mobility_update_device" not in {t.name for t in await server(fake).list_tools()}
    srv = server(fake, allow_writes=True)
    with pytest.raises(Exception, match="together"):
        await call(srv, "mobility_update_device", device="Van 1", wifi_ssid="x")
    with pytest.raises(Exception, match="unknown lan fields"):
        await call(srv, "mobility_update_device", device="Van 1", lan={"wan": 1})
    assert not fake.requests
