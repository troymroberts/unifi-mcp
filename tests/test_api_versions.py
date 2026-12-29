import copy
import json

import httpx
import pytest
from test_server import call

from unifi_mcp import spec
from unifi_mcp.config import Settings
from unifi_mcp.server import create_server


def test_manifest_matches_bundled_files():
    import hashlib
    for api, entry in spec.manifest()["apis"].items():
        body = spec._read(entry["file"])
        assert hashlib.sha256(body).hexdigest() == entry["sha256"], api
        assert json.loads(body)["paths"], api
    assert spec.NETWORK_SPEC == f"network-{spec.NETWORK_VERSION}.json"


def test_diff_reports_added_removed_changed():
    old = spec.load()
    new = copy.deepcopy(old)
    del new["paths"]["/v1/sites/{siteId}/hotspot/guests"]
    new["paths"]["/v1/sites/{siteId}/new-thing"] = {"get": {"summary": "New Thing"}}
    new["paths"]["/v1/sites"]["get"]["parameters"] = []
    new["paths"]["/v1/sites/{siteId}/networks"]["get"]["description"] = "text-only edit is ignored"
    d = spec.diff(old, new)
    assert d["added"] == ["GET /v1/sites/{siteId}/new-thing - New Thing"]
    assert [r.split(" - ")[0] for r in d["removed"]] == ["DELETE /v1/sites/{siteId}/hotspot/guests",
                                                         "GET /v1/sites/{siteId}/hotspot/guests"]
    assert d["changed"] == ["GET /v1/sites"]


def docs_transport(version: str, body: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.strip("/") in spec.manifest()["apis"] and path.endswith("/"):
            api = path.strip("/")
            v = version if api == "network" else spec.bundled(api)["version"]
            return httpx.Response(302, headers={"location": f"https://developer.ui.com/{api}/v{v}/gettingstarted"})
        if path.endswith("/gettingstarted"):
            return httpx.Response(200, text="docs")
        if path == f"/network/v{version}/openapi.json":
            return httpx.Response(200, content=body)
        for api in [a for a in spec.manifest()["apis"] if a != "network"]:
            if path == f"/{api}/v{spec.bundled(api)['version']}/openapi.json":
                return httpx.Response(200, content=spec._read(spec.bundled(api)["file"]))
        return httpx.Response(404)
    return httpx.MockTransport(handler)


@pytest.mark.parametrize("version,status", [("99.0.1", "new version"), (spec.NETWORK_VERSION, "same version, content changed")])
async def test_check_upstream_detects_drift(version, status):
    new = copy.deepcopy(spec.load())
    new["paths"]["/v1/sites/{siteId}/new-thing"] = {"get": {"summary": "New Thing"}}
    async with httpx.AsyncClient(transport=docs_transport(version, json.dumps(new).encode())) as client:
        r = await spec.check_upstream(client, "network")
        current = await spec.check_upstream(client, "protect")
    assert r["status"] == status and r["latest"] == version
    assert r["diff"]["added"] == ["GET /v1/sites/{siteId}/new-thing - New Thing"]
    assert current["status"] == "current" and "diff" not in current


async def test_api_versions_tool():
    srv = create_server(Settings(sm_api_key="k"), transport=docs_transport(spec.NETWORK_VERSION, spec._read(spec.NETWORK_SPEC)))
    out = await call(srv, "api_versions")
    assert out["built_against"]["network"]["version"] == spec.NETWORK_VERSION and "upstream" not in out
    out = await call(srv, "api_versions", check_upstream=True)
    assert [u["status"] for u in out["upstream"]] == ["current"] * len(spec.manifest()["apis"])


async def test_api_key_info_tool():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/whoami" and request.headers["X-API-Key"] == "k"
        return httpx.Response(200, json={"data": {"key": {"id": "x", "type": "SITE_MANAGER",
                                                          "expiresAt": "2099-01-01T00:00:00Z"},
                                                  "grants": {"scope": ["read:all"]}}})
    srv = create_server(Settings(sm_api_key="k"), transport=httpx.MockTransport(handler))
    out = await call(srv, "api_key_info")
    assert out["key"]["type"] == "SITE_MANAGER" and out["expires_in_days"] > 25000
