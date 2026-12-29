"""UniFi InnerSpace tools (read-only).

InnerSpace is the floor-plan / RF-planning app on UniFi OS. Its Integration API
(``/innerspace/integration/v1``, spec bundled as specs/innerspace-*.json) only reads: floor plans,
where APs and switches are placed on them, devices not yet placed, plan images and the raw project.
Positions come in image pixels; each floor plan's ``ppm`` (pixels per metre) and origin turn them
into metres, which is what makes AP-to-AP distances possible.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.types import ToolAnnotations

from . import spec
from .client import INNERSPACE_APP, NetworkAPI
from .resolve import Resolver, _match

READ = ToolAnnotations(read_only_hint=True, open_world_hint=True)


def to_metres(item: dict[str, Any], plan: dict[str, Any] | None) -> dict[str, float] | None:
    ppm = (plan or {}).get("ppm")
    if not ppm or item.get("x") is None or item.get("y") is None:
        return None
    return {"x_m": round((item["x"] - (plan.get("origin_x") or 0)) / ppm, 2),
            "y_m": round((item["y"] - (plan.get("origin_y") or 0)) / ppm, 2)}


def nearest_neighbours(aps: list[dict[str, Any]], count: int) -> None:
    """Add `nearest_aps` (same floor plan only; other floors have no shared scale) to each AP row."""
    for ap in aps:
        if "x_m" not in ap:
            continue
        others = [(math.hypot(o["x_m"] - ap["x_m"], o["y_m"] - ap["y_m"]), o) for o in aps
                  if o is not ap and "x_m" in o and o.get("floor_plan_id") == ap.get("floor_plan_id")]
        ap["nearest_aps"] = [{"name": o["name"], "distance_m": round(d, 1)} for d, o in sorted(others,
                                                                                         key=lambda t: t[0])[:count]]


def register(mcp: MCPServer, resolver: Resolver, api: NetworkAPI, guard) -> None:
    async def get(console: str | None, path: str, params: dict[str, Any] | None = None, raw: bool = False):
        target = await resolver.console(console)
        return target, await api.request(target, "GET", path, params=params, app=INNERSPACE_APP, raw=raw)

    async def plans(console: str | None, site_id: str | None) -> list[dict[str, Any]]:
        _, data = await get(console, "/v1/floor_plans", {"siteId": site_id})
        return (data or {}).get("floor_plans") or []

    @mcp.tool(annotations=READ)
    @guard
    async def innerspace_floor_plans(console: str | None = None, site_id: str | None = None) -> dict[str, Any]:
        """InnerSpace floor plans on a console: name, floor number, scale (pixels per metre) and real size in
        metres. site_id is passed to InnerSpace's own siteId filter (UniFi site id)."""
        rows = []
        for p in await plans(console, site_id):
            ppm = p.get("ppm")
            rows.append({**{k: p.get(k) for k in ("id", "name", "floor_number", "ppm", "site_id")},
                         "width_m": round(p["width"] / ppm, 1) if ppm and p.get("width") else None,
                         "height_m": round(p["height"] / ppm, 1) if ppm and p.get("height") else None})
        return {"floor_plans": rows}

    @mcp.tool(annotations=READ)
    @guard
    async def innerspace_device_positions(
        console: str | None = None, site_id: str | None = None, floor_plan: str | None = None,
        kind: Literal["all", "access_points", "switches"] = "all", nearest: int = 3,
    ) -> dict[str, Any]:
        """Where APs and switches are placed on the InnerSpace floor plans: position in metres from the plan
        origin, AP mounting height, azimuth and mount, online/offline, and for each AP the `nearest` other APs
        on the same floor plan with their distance in metres (useful next to list_ap_neighbors when judging
        co-channel interference or transmit power). floor_plan = name or id to keep one plan."""
        all_plans = await plans(console, site_id)
        by_id = {p["id"]: p for p in all_plans}
        plan_filter = None
        if floor_plan:
            plan_filter = _match(floor_plan, [(p["id"], p) for p in all_plans] + [(p.get("name") or "", p)
                                                                                for p in all_plans], "floor plan")["id"]
        out: dict[str, Any] = {}
        for k, path in (("access_points", "/v1/access_points"), ("switches", "/v1/switches")):
            if kind not in ("all", k):
                continue
            _, data = await get(console, path, {"siteId": site_id})
            rows = []
            for d in (data or {}).get(k) or []:
                if plan_filter and d.get("floor_plan_id") != plan_filter:
                    continue
                plan = by_id.get(d.get("floor_plan_id"))
                row = {key: d.get(key) for key in ("name", "model", "mac", "status", "floor_plan_id", "height",
                                                    "azimuth", "mount", "type") if d.get(key) is not None}
                row["floor_plan"] = (plan or {}).get("name")
                row.update(to_metres(d, plan) or {"position": "floor plan scale unknown"})
                rows.append(row)
            if k == "access_points" and nearest > 0:
                nearest_neighbours(rows, nearest)
            out[k] = rows
        return out

    @mcp.tool(annotations=READ)
    @guard
    async def innerspace_unplaced(console: str | None = None, site_id: str | None = None) -> dict[str, Any]:
        """Managed APs and switches that are not placed on any InnerSpace floor plan (a gap list for
        keeping the plans complete)."""
        _, data = await get(console, "/v1/inventory", {"siteId": site_id})
        devices = (data or {}).get("devices") or []
        return {"count": len(devices), "devices": devices}

    @mcp.tool(annotations=READ)
    @guard
    async def innerspace_floor_plan_image(floor_plan: str, console: str | None = None) -> Image:
        """The floor plan image (name or id) as stored in InnerSpace."""
        all_plans = await plans(console, None)
        plan = _match(floor_plan, [(p["id"], p) for p in all_plans] + [(p.get("name") or "", p) for p in all_plans],
                      "floor plan")
        filename = (plan.get("image_url") or "").rstrip("/").split("/")[-1]
        if not filename:
            raise ValueError(f"floor plan {plan.get('name')} has no image")
        _, (data, content_type) = await get(console, f"/v1/assets/{plan['id']}/{filename}", raw=True)
        return Image(data=data, format=(content_type.split("/")[-1].split(";")[0] or "png"))

    @mcp.tool(annotations=READ)
    @guard
    async def innerspace_api_request(path: str, console: str | None = None,
                                     query: dict[str, Any] | None = None) -> Any:
        """Read-only GET on any InnerSpace Integration API path, e.g. /v1/project?mode=2D (full project:
        shapes, plans, products, wall types, attenuation objects; large). Paths: innerspace_api_endpoints."""
        if not path.startswith("/v1/"):
            raise ValueError("path must start with /v1/")
        _, data = await get(console, path, query)
        return data

    @mcp.tool(annotations=READ)
    async def innerspace_api_endpoints(search: str | None = None) -> list[dict[str, str]]:
        """Operations in the bundled InnerSpace Integration API spec (all read-only GETs)."""
        return spec.search(search, None, api="innerspace")
