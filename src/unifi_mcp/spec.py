"""Bundled UniFi OpenAPI specs: the versions this plugin is built against, search/describe for the
generic Network request tool, and drift checks against what developer.ui.com publishes now."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib import resources
from typing import Any

import httpx

METHODS = ("get", "post", "put", "patch", "delete")
MAX_REF_DEPTH = 6
DOCS_BASE = "https://developer.ui.com"


def _read(name: str) -> bytes:
    return resources.files("unifi_mcp.specs").joinpath(name).read_bytes()


@lru_cache(maxsize=None)
def manifest() -> dict[str, Any]:
    """specs/manifest.json: per API the version, file, docs URL, fetch date and sha256 we build against."""
    return json.loads(_read("manifest.json"))


def bundled(api: str) -> dict[str, Any]:
    try:
        return manifest()["apis"][api]
    except KeyError:
        raise KeyError(f"no bundled spec for {api!r}; known: {sorted(manifest()['apis'])}") from None


NETWORK_SPEC = bundled("network")["file"]
NETWORK_VERSION = bundled("network")["version"]


@lru_cache(maxsize=None)
def load(name: str = NETWORK_SPEC) -> dict[str, Any]:
    return json.loads(_read(name))


def operations(spec: dict[str, Any] | None = None) -> list[dict[str, str]]:
    spec = spec or load()
    ops = []
    for path, item in spec["paths"].items():
        for method in METHODS:
            if method in item:
                ops.append({"method": method.upper(), "path": path, "summary": item[method].get("summary", "")})
    return ops


def search(query: str | None = None, method: str | None = None, api: str = "network") -> list[dict[str, str]]:
    terms = (query or "").lower().split()
    return [
        op
        for op in operations(load(bundled(api)["file"]))
        if (not method or op["method"] == method.upper())
        and all(t in f"{op['path']} {op['summary']}".lower() for t in terms)
    ]


def _resolve(node: Any, spec: dict[str, Any], depth: int = 0) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].split("/")[-1]
            if depth >= MAX_REF_DEPTH:
                return {"$ref": name}
            return _resolve(spec["components"]["schemas"][name], spec, depth + 1)
        return {k: _resolve(v, spec, depth) for k, v in node.items() if k not in ("example", "examples")}
    if isinstance(node, list):
        return [_resolve(v, spec, depth) for v in node]
    return node


def describe(method: str, path: str, api: str = "network") -> dict[str, Any]:
    spec = load(bundled(api)["file"])
    item = spec["paths"].get(path)
    op = item.get(method.lower()) if item else None
    if not op:
        raise KeyError(f"{method.upper()} {path} is not in the {api} API spec; use {api}_api_endpoints")
    body = (op.get("requestBody") or {}).get("content", {}).get("application/json", {}).get("schema")
    return {
        "method": method.upper(),
        "path": path,
        "summary": op.get("summary"),
        "description": op.get("description"),
        "parameters": [
            {"name": p["name"], "in": p["in"], "required": p.get("required", False), "schema": p.get("schema")}
            for p in (op.get("parameters") or [])
        ],
        "requestBody": _resolve(body, spec) if body else None,
    }


# ---------------------------------------------------------------- drift against developer.ui.com


def op_map(doc: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(m.upper(), p): item[m] for p, item in doc.get("paths", {}).items() for m in METHODS if m in item}


def _strip(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strip(v) for k, v in node.items() if k not in ("example", "examples", "description", "summary")}
    if isinstance(node, list):
        return [_strip(v) for v in node]
    return node


def diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Operations added/removed, operations whose parameters/body/responses changed, and schemas
    added/removed/changed. Text-only edits (descriptions, examples) are ignored."""
    oa, ob = op_map(old), op_map(new)
    fmt = lambda keys, ops: [f"{m} {p} - {ops[(m, p)].get('summary', '')}".rstrip(" -")
                             for m, p in sorted(keys, key=lambda k: (k[1], k[0]))]
    changed = [f"{m} {p}" for m, p in sorted(set(oa) & set(ob), key=lambda k: (k[1], k[0]))
               if _strip(oa[(m, p)]) != _strip(ob[(m, p)])]
    sa = old.get("components", {}).get("schemas", {})
    sb = new.get("components", {}).get("schemas", {})
    return {
        "operations": {"old": len(oa), "new": len(ob)},
        "added": fmt(set(ob) - set(oa), ob),
        "removed": fmt(set(oa) - set(ob), oa),
        "changed": changed,
        "schemas_added": sorted(set(sb) - set(sa)),
        "schemas_removed": sorted(set(sa) - set(sb)),
        "schemas_changed": sorted(k for k in set(sa) & set(sb) if _strip(sa[k]) != _strip(sb[k])),
    }


async def latest_version(client: httpx.AsyncClient, api: str) -> str:
    """developer.ui.com/<api>/ redirects to the current version, e.g. /network/v11.1.65/gettingstarted."""
    r = await client.get(f"{DOCS_BASE}/{api}/", follow_redirects=True)
    r.raise_for_status()
    parts = r.url.path.strip("/").split("/")
    if len(parts) < 2 or not parts[1].startswith("v"):
        raise ValueError(f"cannot read a version from {r.url}")
    return parts[1][1:]


async def fetch(client: httpx.AsyncClient, api: str, version: str) -> bytes:
    r = await client.get(f"{DOCS_BASE}/{api}/v{version}/openapi.json", follow_redirects=True)
    r.raise_for_status()
    return r.content


async def check_upstream(client: httpx.AsyncClient, api: str) -> dict[str, Any]:
    """Compare one bundled spec with the newest published one. The version label alone is not enough:
    Site Manager changed under the same 1.0.0, so the sha256 is compared as well."""
    ours = bundled(api)
    latest = await latest_version(client, api)
    body = await fetch(client, api, latest)
    sha = hashlib.sha256(body).hexdigest()
    out: dict[str, Any] = {"api": api, "built_against": ours["version"], "fetched": ours.get("fetched"),
                           "latest": latest, "version_changed": latest != ours["version"],
                           "content_changed": sha != ours.get("sha256")}
    if out["content_changed"]:
        out["diff"] = diff(json.loads(_read(ours["file"])), json.loads(body))
    out["status"] = ("current" if not out["content_changed"]
                     else "new version" if out["version_changed"] else "same version, content changed")
    return out
