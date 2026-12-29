"""UniFi Mobility tools (UniFi Mobile Routers: UMR, UMR Ultra).

The Mobility API (spec bundled as specs/mobility-*.json) is a cloud API on api.ui.com under
``/v1/mobility``, authenticated with the same X-API-Key header as Site Manager; the key needs the
``mobility`` app scope (``read:mobility``; ``write:mobility`` for the PUTs). Devices live in
*workspaces*, not consoles. Cellular backup units adopted in UniFi Network (U-LTE, 5G Max) are not
Mobility devices and do not appear here. Limit: 100 requests/minute per key.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import spec
from .client import SiteManagerAPI
from .config import Settings
from .resolve import _match

READ = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True)
BASE = "/v1/mobility/workspaces"
PAGE = 200
MAX_ITEMS = 2000


def register(mcp: MCPServer, settings: Settings, sm: SiteManagerAPI, guard) -> None:
    async def paged(path: str, limit: int = MAX_ITEMS) -> dict[str, Any]:
        items: list[Any] = []
        total = None
        while len(items) < limit:
            page = await sm.get(path, {"offset": len(items), "limit": min(PAGE, limit - len(items))})
            data = (page or {}).get("data") or []
            items.extend(data)
            total = (page or {}).get("total", total)
            if not data or (total is not None and len(items) >= total):
                break
        return {"total": total if total is not None else len(items), "items": items,
                "truncated": total is not None and len(items) < total}

    async def workspace_id(query: str | None) -> str:
        spaces = (await sm.get(BASE) or {}).get("data") or []
        if not spaces:
            raise ToolError("no Mobility workspaces visible to this key (needs the 'mobility' app scope)")
        if not query:
            if len(spaces) == 1:
                return spaces[0]["id"]
            raise ToolError("several workspaces; pass workspace= (name or id): "
                            + ", ".join(w.get("name") or w["id"] for w in spaces))
        return _match(query, [(w["id"], w) for w in spaces] + [(w.get("name") or "", w) for w in spaces],
                      "workspace")["id"]

    async def device_id(ws: str, query: str) -> str:
        devices = (await paged(f"{BASE}/{ws}/devices"))["items"]
        candidates = [(d["id"], d) for d in devices] + [(d.get("name") or "", d) for d in devices] + \
                     [(d.get("mac_address") or "", d) for d in devices]
        return _match(query, candidates, "mobility device")["id"]

    @mcp.tool(annotations=READ)
    @guard
    async def mobility_workspaces(include_admins: bool = False) -> list[dict[str, Any]]:
        """UniFi Mobility workspaces (where Mobile Routers - UMR / UMR Ultra - are registered); with
        include_admins, each workspace's admins and their Mobility permission level."""
        spaces = (await sm.get(BASE) or {}).get("data") or []
        if include_admins:
            for w in spaces:
                w["admins"] = (await sm.get(f"{BASE}/{w['id']}/admins") or {}).get("data") or []
        return spaces

    @mcp.tool(annotations=READ)
    @guard
    async def mobility_devices(workspace: str | None = None) -> dict[str, Any]:
        """Mobile Routers in a workspace (name or id; optional when there is one): model, state, firmware, MAC."""
        ws = await workspace_id(workspace)
        return {"workspace": ws, **(await paged(f"{BASE}/{ws}/devices"))}

    @mcp.tool(annotations=READ)
    @guard
    async def mobility_device(device: str, workspace: str | None = None, include_clients: bool = False) -> dict[str, Any]:
        """Full detail of one Mobile Router (name, id or MAC): WAN, cellular (ISP, signal, data usage), Wi-Fi,
        VPN, firewall rules, subscription plan and GPS location; with include_clients its online/offline/blocked
        clients."""
        ws = await workspace_id(workspace)
        dev = await device_id(ws, device)
        out = {"workspace": ws, "device": (await sm.get(f"{BASE}/{ws}/devices/{dev}") or {}).get("data")}
        if include_clients:
            out["clients"] = await paged(f"{BASE}/{ws}/devices/{dev}/clients")
        return out

    @mcp.tool(annotations=READ)
    async def mobility_api_endpoints(search: str | None = None) -> list[dict[str, str]]:
        """Operations in the bundled UniFi Mobility API spec."""
        return spec.search(search, None, api="mobility")

    if not settings.allow_writes:
        return

    @mcp.tool(annotations=WRITE)
    @guard
    async def mobility_update_device(
        device: str,
        workspace: str | None = None,
        new_name: str | None = None,
        lan: dict[str, Any] | None = None,
        wifi_ssid: str | None = None,
        wifi_password: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Change a Mobile Router: new_name; lan = partial LAN/DHCP settings {host_address, dhcp_mode: dhcp|none,
        dhcp_range_start, dhcp_range_stop, dhcp_lease_time}; Wi-Fi SSID + password (both required together;
        clients must reconnect). Needs a key with write:mobility and workspace Admin. Dry-run unless confirm=true."""
        if (wifi_ssid is None) != (wifi_password is None):
            raise ValueError("wifi_ssid and wifi_password must be given together")
        allowed = {"host_address", "dhcp_mode", "dhcp_range_start", "dhcp_range_stop", "dhcp_lease_time"}
        if lan and (bad := set(lan) - allowed):
            raise ValueError(f"unknown lan fields {sorted(bad)}; allowed: {sorted(allowed)}")
        if lan and lan.get("dhcp_mode") not in (None, "dhcp", "none"):
            raise ValueError("dhcp_mode must be 'dhcp' or 'none'")
        if not (new_name or lan or wifi_ssid):
            raise ValueError("nothing to change: give new_name, lan and/or wifi_ssid + wifi_password")
        ws = await workspace_id(workspace)
        dev = await device_id(ws, device)
        path = f"{BASE}/{ws}/devices/{dev}"
        calls: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        if new_name:
            calls.append((path, {"name": new_name}, {"name": new_name}))
        if lan:
            calls.append((f"{path}/network", lan, lan))
        if wifi_ssid is not None:
            calls.append((f"{path}/wireless", {"ssid": wifi_ssid, "password": wifi_password},
                          {"ssid": wifi_ssid, "password": "********"}))
        preview = [{"method": "PUT", "path": p, "body": shown} for p, _, shown in calls]
        if not confirm:
            return {"dry_run": True, "workspace": ws, "device": dev, "calls": preview,
                    "next": "Show this to the user; re-run the same call with confirm=true to execute."}
        for p, body, _ in calls:
            await sm.request("PUT", p, body=body)
        return {"executed": True, "workspace": ws, "device": dev, "calls": preview}
