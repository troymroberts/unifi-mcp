"""UniFi Protect tools.

Devices, snapshots, streams, PTZ, alarms, sirens/relays, POS events and generic calls use the
official Protect Integration API (``/protect/integration/v1``, spec bundled as specs/protect-*.json). Event history is not part of that API, so events and
license plates read Protect's internal API (``/protect/api``), which the cloud Connector
also forwards with the Site Manager key. The internal API is undocumented and may change.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import spec
from .client import PROTECT_APP, PROTECT_INTERNAL_APP, NetworkAPI, NetworkTarget
from .config import Settings
from .resolve import Resolver, ResolveError, _match

READ = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True)
CACHE_TTL = 300
MAX_EVENTS = 2000

PROTECT_DEVICE_PATHS: dict[str, str] = {
    "nvrs": "/v1/nvrs",
    "viewers": "/v1/viewers",
    "liveviews": "/v1/liveviews",
    "lights": "/v1/lights",
    "sensors": "/v1/sensors",
    "sirens": "/v1/sirens",
    "speakers": "/v1/speakers",
    "chimes": "/v1/chimes",
    "relays": "/v1/relays",
    "bridges": "/v1/bridges",
    "link-stations": "/v1/link-stations",
    "alarm-hubs": "/v1/alarm-hubs",
    "fobs": "/v1/fobs",
    "arm-profiles": "/v1/arm-profiles",
    "users": "/v1/users",
    "ulp-users": "/v1/ulp-users",
    "external-arm-profiles": "/v1/external/arm-profiles",
}
ProtectDevice = Literal[
    "nvrs", "viewers", "liveviews", "lights", "sensors", "sirens", "speakers", "chimes", "relays",
    "bridges", "link-stations", "alarm-hubs", "fobs", "arm-profiles", "users", "ulp-users", "external-arm-profiles",
]
# Kinds whose single records live at <path>/{id} and can be PATCHed.
PatchableDevice = Literal["cameras", "lights", "sensors", "sirens", "speakers", "chimes", "relays", "bridges",
                          "link-stations", "alarm-hubs", "fobs", "viewers", "liveviews"]
StreamQuality = Literal["high", "medium", "low", "package"]
SmartType = Literal["person", "vehicle", "package", "licensePlate", "face", "animal"]


def summarize_camera(cam: dict[str, Any]) -> dict[str, Any]:
    supported = (cam.get("featureFlags") or {}).get("smartDetectTypes") or []
    enabled = (cam.get("smartDetectSettings") or {}).get("objectTypes") or []
    return {
        "id": cam.get("id"),
        "name": cam.get("name"),
        "model": cam.get("type") or cam.get("modelKey"),
        "state": cam.get("state"),
        "mac": cam.get("mac"),
        "smart_detect_supported": supported,
        "smart_detect_enabled": enabled,
        "license_plates": "enabled" if "licensePlate" in enabled
        else ("supported, off" if "licensePlate" in supported else "no"),
    }


def plates_from_event(event: dict[str, Any]) -> list[dict[str, Any]]:
    """Plate readings in an event. Protect has stored them in a few places across versions."""
    meta = event.get("metadata") or {}
    found: dict[str, dict[str, Any]] = {}
    plate = meta.get("licensePlate")
    if isinstance(plate, dict) and plate.get("name"):
        found[plate["name"]] = {"plate": plate["name"], "confidence": plate.get("confidenceLevel")}
    for thumb in meta.get("detectedThumbnails") or []:
        name = thumb.get("name")
        if not name or thumb.get("type") not in ("vehicle", "licensePlate"):
            continue
        attrs = thumb.get("attributes") or {}
        entry = found.setdefault(name, {"plate": name})
        entry.setdefault("confidence", thumb.get("confidence"))
        for key, attr in (("vehicle_type", "vehicleType"), ("color", "color")):
            value = attrs.get(attr)
            if isinstance(value, dict):
                value = value.get("val")
            if value:
                entry[key] = value
    return list(found.values())


def register(
    mcp: MCPServer,
    settings: Settings,
    resolver: Resolver,
    api: NetworkAPI,
    execute_write: Callable[..., Awaitable[dict[str, Any]]],
    guard: Callable,
) -> None:
    cameras_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
    tz_cache: dict[str, ZoneInfo] = {}

    async def cameras(target: NetworkTarget, refresh: bool = False) -> list[dict[str, Any]]:
        cached = cameras_cache.get(target.root)
        if refresh or not cached or time.monotonic() - cached[0] > CACHE_TTL:
            cached = (time.monotonic(), await api.request(target, "GET", "/v1/cameras", app=PROTECT_APP))
            cameras_cache[target.root] = cached
        return cached[1]

    async def camera_id(target: NetworkTarget, query: str) -> str:
        cams = await cameras(target)
        candidates = [(c["id"], c) for c in cams] + [(c.get("name") or "", c) for c in cams]
        return _match(query, candidates, "camera")["id"]

    def kind_path(kind: str) -> str:
        return "/v1/cameras" if kind == "cameras" else PROTECT_DEVICE_PATHS[kind]

    async def object_id(target: NetworkTarget, kind: str, query: str) -> str:
        """Resolve a Protect object of `kind` by id or name (cameras use the cached camera list)."""
        if kind == "cameras":
            return await camera_id(target, query)
        items = await api.request(target, "GET", kind_path(kind), app=PROTECT_APP)
        items = items.get("data", []) if isinstance(items, dict) else (items or [])
        candidates = [(i.get("id") or "", i) for i in items] + [(i.get("name") or i.get("title") or "", i)
                                                               for i in items]
        return _match(query, candidates, kind.rstrip("s"))["id"]

    async def timezone(target: NetworkTarget, override: str | None) -> ZoneInfo:
        name = override
        if not name:
            if target.root not in tz_cache:
                try:
                    nvr = await api.request(target, "GET", "/nvr", app=PROTECT_INTERNAL_APP)
                    tz_cache[target.root] = ZoneInfo(nvr.get("timezone") or "UTC")
                except Exception:
                    tz_cache[target.root] = ZoneInfo("UTC")
            return tz_cache[target.root]
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown timezone '{name}'") from exc

    def window(tz: ZoneInfo, date: str | None, hours: float | None) -> tuple[datetime, datetime]:
        now = datetime.now(tz)
        if hours:
            return now - timedelta(hours=hours), now
        if not date or date == "today":
            day = now.date()
        elif date == "yesterday":
            day = now.date() - timedelta(days=1)
        else:
            day = datetime.strptime(date, "%Y-%m-%d").date()
        start = datetime(day.year, day.month, day.day, tzinfo=tz)
        return start, min(start + timedelta(days=1), now)

    async def fetch_events(
        target: NetworkTarget, start: datetime, end: datetime, *, smart_types: list[str] | None,
        camera: str | None, event_types: list[str] | None, limit: int,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "start": int(start.timestamp() * 1000),
            "end": int(end.timestamp() * 1000),
            "limit": min(limit, MAX_EVENTS),
            "orderDirection": "DESC",
        }
        if event_types:
            params["types"] = event_types
        if smart_types:
            params["smartDetectTypes"] = smart_types
        if camera:
            params["cameras"] = [await camera_id(target, camera)]
        events = await api.request(target, "GET", "/events", params=params, app=PROTECT_INTERNAL_APP)
        if not isinstance(events, list):
            raise ToolError(f"unexpected events response from Protect: {str(events)[:200]}")
        return events

    def local_time(ms: int | None, tz: ZoneInfo) -> str | None:
        return datetime.fromtimestamp(ms / 1000, tz).isoformat(timespec="seconds") if ms else None

    @mcp.tool(annotations=READ)
    @guard
    async def protect_list_cameras(console: str | None = None, refresh: bool = False) -> list[dict[str, Any]]:
        """Protect cameras on a console: name, model, state and which smart detections (person, vehicle,
        licensePlate, face, ...) are supported and enabled."""
        target = await resolver.console(console)
        return [summarize_camera(c) for c in await cameras(target, refresh)]

    @mcp.tool(annotations=READ)
    @guard
    async def protect_list_devices(kind: ProtectDevice, console: str | None = None) -> Any:
        """Other Protect objects: nvrs, viewers, liveviews, lights, sensors, sirens, speakers, chimes,
        relays, bridges, link-stations, alarm-hubs, fobs, arm-profiles, users, ulp-users (UniFi Identity users),
        external-arm-profiles."""
        target = await resolver.console(console)
        return await api.request(target, "GET", PROTECT_DEVICE_PATHS[kind], app=PROTECT_APP)

    @mcp.tool(annotations=READ)
    @guard
    async def protect_camera_snapshot(camera: str, console: str | None = None, high_quality: bool = False) -> Image:
        """Current still image from a camera (name or id)."""
        target = await resolver.console(console)
        cam = await camera_id(target, camera)
        data, content_type = await api.request(
            target, "GET", f"/v1/cameras/{cam}/snapshot", params={"highQuality": str(high_quality).lower()},
            app=PROTECT_APP, raw=True,
        )
        return Image(data=data, format=(content_type.split("/")[-1].split(";")[0] or "jpeg"))

    @mcp.tool(annotations=READ)
    @guard
    async def protect_events(
        console: str | None = None,
        date: str | None = None,
        hours: float | None = None,
        smart_types: list[SmartType] | None = None,
        camera: str | None = None,
        event_types: list[str] | None = None,
        limit: int = 200,
        timezone_name: str | None = None,
    ) -> dict[str, Any]:
        """Protect event history (motion, smart detections, rings, ...), newest first.
        Window: date ('today' default, 'yesterday' or YYYY-MM-DD in the NVR's timezone) or the last
        `hours`. Filter by smart_types (e.g. ['person']), camera (name or id) and event_types
        (e.g. ['smartDetectZone', 'smartDetectLine', 'motion', 'ring'])."""
        target = await resolver.console(console)
        tz = await timezone(target, timezone_name)
        start, end = window(tz, date, hours)
        events = await fetch_events(target, start, end, smart_types=list(smart_types or []) or None,
                                    camera=camera, event_types=event_types, limit=limit)
        names = {c["id"]: c.get("name") for c in await cameras(target)}
        rows = []
        for e in events:
            row = {
                "time": local_time(e.get("start"), tz),
                "end": local_time(e.get("end"), tz),
                "camera": names.get(e.get("camera"), e.get("camera")),
                "type": e.get("type"),
                "smart_types": e.get("smartDetectTypes"),
                "score": e.get("score"),
                "id": e.get("id"),
            }
            if plates := plates_from_event(e):
                row["plates"] = plates
            rows.append(row)
        return {"console": target.label, "timezone": str(tz), "from": start.isoformat(timespec="seconds"),
                "to": end.isoformat(timespec="seconds"), "count": len(rows), "truncated": len(events) >= limit,
                "events": rows}

    @mcp.tool(annotations=READ)
    @guard
    async def protect_license_plates(
        console: str | None = None,
        date: str | None = None,
        hours: float | None = None,
        camera: str | None = None,
        limit: int = 1000,
        timezone_name: str | None = None,
    ) -> dict[str, Any]:
        """License plates read by Protect LPR cameras, newest first, plus a per-plate summary.
        Window: date ('today' default, 'yesterday' or YYYY-MM-DD in the NVR's timezone) or the last `hours`."""
        target = await resolver.console(console)
        tz = await timezone(target, timezone_name)
        start, end = window(tz, date, hours)
        events = await fetch_events(target, start, end, smart_types=["licensePlate"], camera=camera,
                                    event_types=["smartDetectZone", "smartDetectLine"], limit=limit)
        names = {c["id"]: c.get("name") for c in await cameras(target)}
        detections, summary = [], {}
        for e in events:
            for p in plates_from_event(e):
                when = local_time(e.get("start"), tz)
                detections.append({"time": when, "camera": names.get(e.get("camera"), e.get("camera")),
                                   **p, "event_id": e.get("id")})
                s = summary.setdefault(p["plate"], {"plate": p["plate"], "sightings": 0, "first": when, "last": when})
                s["sightings"] += 1
                s["first"] = min(s["first"], when)
                s["last"] = max(s["last"], when)
        lpr = [c.get("name") for c in await cameras(target)
               if "licensePlate" in ((c.get("smartDetectSettings") or {}).get("objectTypes") or [])]
        return {
            "console": target.label, "timezone": str(tz),
            "from": start.isoformat(timespec="seconds"), "to": end.isoformat(timespec="seconds"),
            "lpr_cameras": lpr,
            "plate_events": len(events),
            "events_without_plate_text": sum(1 for e in events if not plates_from_event(e)),
            "unique_plates": len(summary),
            "plates": sorted(summary.values(), key=lambda s: s["last"], reverse=True),
            "detections": detections,
            "truncated": len(events) >= limit,
        }

    @mcp.tool(annotations=READ)
    @guard
    async def protect_get(kind: Literal["cameras"] | PatchableDevice | ProtectDevice, device: str,
                          console: str | None = None) -> Any:
        """Full record of one Protect object (camera, light, sensor, siren, relay, ...) by name or id."""
        target = await resolver.console(console)
        oid = await object_id(target, kind, device)
        return await api.request(target, "GET", f"{kind_path(kind)}/{oid}", app=PROTECT_APP)

    @mcp.tool(annotations=READ)
    @guard
    async def protect_app_info(console: str | None = None) -> dict[str, Any]:
        """Protect application version on a console (GET /v1/meta/info), next to the API spec version this
        plugin is built against."""
        target = await resolver.console(console)
        info = await api.request(target, "GET", "/v1/meta/info", app=PROTECT_APP)
        return {"console": target.label, **(info or {}), "plugin_built_against": spec.bundled("protect")["version"]}

    @mcp.tool(annotations=READ)
    @guard
    async def protect_camera_streams(camera: str, console: str | None = None) -> dict[str, Any]:
        """Existing RTSPS stream URLs of a camera per quality (high/medium/low/package; null = not enabled).
        The URLs embed an access token: treat them as credentials and do not paste them into shared places."""
        target = await resolver.console(console)
        cam = await camera_id(target, camera)
        streams = await api.request(target, "GET", f"/v1/cameras/{cam}/rtsps-stream", app=PROTECT_APP)
        return {"console": target.label, "camera": cam, "streams": streams}

    @mcp.tool(annotations=READ)
    async def protect_api_endpoints(search: str | None = None, method: str | None = None) -> list[dict[str, str]]:
        """Search the bundled Protect Integration API spec by words in path/summary (e.g. 'ptz', 'siren').
        Use protect_api_describe for parameters and body schema, protect_api_request to call one."""
        return spec.search(search, method, api="protect")

    @mcp.tool(annotations=READ)
    @guard
    async def protect_api_describe(method: str, path: str) -> dict[str, Any]:
        """Parameters and request body schema for one Protect Integration API operation (path as listed)."""
        return spec.describe(method, path, api="protect")

    if settings.allow_writes:
        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_ptz(camera: str, action: Literal["goto", "patrol_start", "patrol_stop"],
                              slot: int | None = None, console: str | None = None,
                              confirm: bool = False) -> dict[str, Any]:
            """PTZ camera: goto a preset (slot -1 = home, 0+ = saved presets), start a patrol (slot 0-4) or stop
            the running patrol. Dry-run unless confirm=true."""
            if action != "patrol_stop" and slot is None:
                raise ValueError(f"{action} needs slot")
            if action == "patrol_start" and not 0 <= slot <= 4:
                raise ValueError("patrol slot must be 0-4")
            target = await resolver.console(console)
            cam = await camera_id(target, camera)
            path = {"goto": f"/v1/cameras/{cam}/ptz/goto/{slot}",
                    "patrol_start": f"/v1/cameras/{cam}/ptz/patrol/start/{slot}",
                    "patrol_stop": f"/v1/cameras/{cam}/ptz/patrol/stop"}[action]
            return await execute_write(target, "POST", path, None, confirm, app=PROTECT_APP)

        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_set_camera_streams(camera: str, action: Literal["create", "delete"],
                                             qualities: list[StreamQuality], console: str | None = None,
                                             confirm: bool = False) -> dict[str, Any]:
            """Create or delete a camera's RTSPS streams for the given qualities. Deleting breaks any NVR/bridge
            reading that stream. Dry-run unless confirm=true; create returns the new URLs (credentials)."""
            target = await resolver.console(console)
            cam = await camera_id(target, camera)
            path = f"/v1/cameras/{cam}/rtsps-stream"
            if action == "create":
                return await execute_write(target, "POST", path, {"qualities": list(qualities)}, confirm,
                                           app=PROTECT_APP)
            return await execute_write(target, "DELETE", path, None, confirm, {"qualities": list(qualities)},
                                       app=PROTECT_APP)

        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_update_device(kind: PatchableDevice, device: str, settings_patch: dict[str, Any],
                                        console: str | None = None, confirm: bool = False) -> dict[str, Any]:
            """PATCH settings on one Protect object (name or id), e.g. kind='cameras', settings_patch=
            {"name": "Gate"}. Check fields first with protect_api_describe('PATCH', '/v1/<kind>/{id}').
            Dry-run unless confirm=true."""
            target = await resolver.console(console)
            oid = await object_id(target, kind, device)
            return await execute_write(target, "PATCH", f"{kind_path(kind)}/{oid}", settings_patch, confirm,
                                       app=PROTECT_APP)

        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_sound(kind: Literal["sirens", "speakers"], device: str,
                                action: Literal["play", "stop", "test_sound"], duration_s: Literal[5, 10, 20, 30] | None = None,
                                volume: int | None = None, console: str | None = None,
                                confirm: bool = False) -> dict[str, Any]:
            """Sirens: play (duration 5/10/20/30 s), stop or test_sound (volume 1-100). Speakers: stop (their
            siren) or test_sound (volume 0-100). Audible on site. Dry-run unless confirm=true."""
            if action == "play" and kind != "sirens":
                raise ValueError("only sirens can play; speakers support stop and test_sound")
            low = 1 if kind == "sirens" else 0
            if volume is not None and not low <= volume <= 100:
                raise ValueError(f"volume must be {low}-100")
            target = await resolver.console(console)
            oid = await object_id(target, kind, device)
            base = f"{PROTECT_DEVICE_PATHS[kind]}/{oid}"
            if action == "play":
                return await execute_write(target, "POST", f"{base}/play",
                                           {"duration": duration_s} if duration_s else {}, confirm, app=PROTECT_APP)
            if action == "stop":
                return await execute_write(target, "POST", f"{base}/{'stop' if kind == 'sirens' else 'stop-siren'}",
                                           None, confirm, app=PROTECT_APP)
            return await execute_write(target, "POST", f"{base}/test-sound",
                                       {"volume": volume} if volume is not None else {}, confirm, app=PROTECT_APP)

        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_output(kind: Literal["relays", "alarm-hubs"], device: str, output_id: int,
                                 on: bool = True, pulse_ms: int | None = None, delay_s: int | None = None,
                                 duration_s: int | None = None, console: str | None = None,
                                 confirm: bool = False) -> dict[str, Any]:
            """Switch an output: relays -> on/off (optional pulse_ms); alarm-hubs -> enable/disable trigger
            (optional delay_s, duration_s). Can open doors/gates or set off alarms. Dry-run unless confirm=true."""
            target = await resolver.console(console)
            oid = await object_id(target, kind, device)
            if kind == "relays":
                body = {"state": "on" if on else "off"}
                if pulse_ms is not None:
                    body["pulseDuration"] = pulse_ms
                path = f"/v1/relays/{oid}/outputs/{output_id}/activate"
            else:
                body = {"enable": on, "delay": delay_s, "duration": duration_s}
                body = {k: v for k, v in body.items() if v is not None}
                path = f"/v1/alarm-hubs/{oid}/outputs/{output_id}/trigger"
            return await execute_write(target, "POST", path, body, confirm, app=PROTECT_APP)

        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_alarm(action: Literal["arm", "disarm", "set_profile", "external_arm", "external_disarm"],
                                profile: str | None = None, console: str | None = None,
                                confirm: bool = False) -> dict[str, Any]:
            """Alarm Manager: arm / disarm (enable / disable the current arm profile), set_profile (make
            `profile` current), external_arm / external_disarm (an external arm profile). profile = name or id.
            Dry-run unless confirm=true."""
            if action not in ("arm", "disarm") and not profile:
                raise ValueError(f"{action} needs profile")
            target = await resolver.console(console)
            if action in ("arm", "disarm"):
                return await execute_write(target, "POST", f"/v1/arm-profiles/{'enable' if action == 'arm' else 'disable'}",
                                           None, confirm, app=PROTECT_APP)
            if action == "set_profile":
                pid = await object_id(target, "arm-profiles", profile)
                return await execute_write(target, "PATCH", "/v1/arm-profiles/settings", {"armProfileId": pid},
                                           confirm, app=PROTECT_APP)
            pid = await object_id(target, "external-arm-profiles", profile)
            verb = "arm" if action == "external_arm" else "disarm"
            return await execute_write(target, "POST", f"/v1/external/arm-profiles/{pid}/actions/{verb}", None,
                                       confirm, app=PROTECT_APP)

        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_pos_transaction(
            camera: str, external_id: str, amount: float, type: Literal["sale", "refund"] = "sale",
            currency: str | None = None, line_items: list[dict[str, Any]] | None = None,
            location_id: str | None = None, location_name: str | None = None,
            payment_types: list[str] | None = None, timestamp_ms: int | None = None,
            console: str | None = None, confirm: bool = False,
        ) -> dict[str, Any]:
            """Record a point-of-sale transaction as an event on a camera so it overlays the footage (line_items
            = [{"title", "quantity"}]). The overlay only appears where the camera recorded that window; a 200
            means the event was stored, not that video exists. For testing POS integrations. Dry-run unless
            confirm=true."""
            target = await resolver.console(console)
            cam = await camera_id(target, camera)
            body: dict[str, Any] = {"type": type, "externalId": external_id, "amount": amount}
            for key, value in (("currency", currency), ("lineItems", line_items), ("paymentTypes", payment_types),
                               ("timestamp", timestamp_ms)):
                if value is not None:
                    body[key] = value
            if location_id:
                body["location"] = {"id": location_id, **({"name": location_name} if location_name else {})}
            return await execute_write(target, "POST", f"/v1/pos/cameras/{cam}/transactions", body, confirm,
                                       app=PROTECT_APP)

        @mcp.tool(annotations=WRITE)
        @guard
        async def protect_talkback_session(camera: str, console: str | None = None,
                                           confirm: bool = False) -> dict[str, Any]:
            """Open a talkback session on a camera: returns the stream URL (a credential) and audio format
            (codec, sampling rate, bits) to send audio to. Dry-run unless confirm=true."""
            target = await resolver.console(console)
            cam = await camera_id(target, camera)
            return await execute_write(target, "POST", f"/v1/cameras/{cam}/talkback-session", None, confirm,
                                       app=PROTECT_APP)

    @mcp.tool(annotations=WRITE)
    @guard
    async def protect_api_request(
        method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"],
        path: str,
        console: str | None = None,
        api_kind: Literal["integration", "internal"] = "integration",
        query: dict[str, Any] | None = None,
        body: Any = None,
        confirm: bool = False,
    ) -> Any:
        """Call any Protect path. api_kind='integration' is the official API (developer.ui.com/protect,
        e.g. GET /v1/cameras); 'internal' is Protect's own API (e.g. GET /nvr, /events), GET only.
        Non-GET integration calls need UNIFI_ALLOW_WRITES=true and return a dry-run until confirm=true."""
        if not path.startswith("/"):
            raise ValueError("path must start with /")
        target = await resolver.console(console)
        app = PROTECT_APP if api_kind == "integration" else PROTECT_INTERNAL_APP
        if method == "GET":
            return await api.request(target, "GET", path, params=query, app=app)
        if api_kind == "internal":
            raise ResolveError("the internal Protect API is read-only here; use api_kind='integration'")
        return await execute_write(target, method, path, body, confirm, query, app=app)
