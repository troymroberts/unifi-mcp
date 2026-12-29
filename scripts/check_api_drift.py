"""Report how far developer.ui.com's UniFi API specs have drifted from the ones bundled here.

    uv run python scripts/check_api_drift.py            # report (exit 1 if anything drifted)
    uv run python scripts/check_api_drift.py --update   # also replace the bundled specs + manifest

After --update: run the tests, read the diff for removed/changed operations the tools call, bump the
plugin version and add a CHANGELOG entry naming the new spec versions.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import hashlib
import json
import sys
from pathlib import Path

import httpx

from unifi_mcp import spec

SPECS = Path(spec.__file__).parent / "specs"


async def main(update: bool) -> int:
    drifted = False
    data = json.loads((SPECS / "manifest.json").read_text())
    async with httpx.AsyncClient(timeout=60) as client:
        for api, entry in data["apis"].items():
            r = await spec.check_upstream(client, api)
            print(f"\n== {api}: built against {r['built_against']} (fetched {r['fetched']}), "
                  f"latest {r['latest']} -> {r['status']}")
            if r["status"] == "current":
                continue
            drifted = True
            d = r["diff"]
            print(f"   operations {d['operations']['old']} -> {d['operations']['new']}")
            for key in ("added", "removed", "changed", "schemas_added", "schemas_removed", "schemas_changed"):
                for line in d[key]:
                    print(f"   {key:16} {line}")
            if update:
                body = await spec.fetch(client, api, r["latest"])
                old_file = SPECS / entry["file"]
                new_name = f"{api}-{r['latest']}.json"
                (SPECS / new_name).write_bytes(body)
                if new_name != entry["file"]:
                    old_file.unlink()
                    entry["previous"] = entry["version"]
                entry.update(version=r["latest"], file=new_name, docs=f"{spec.DOCS_BASE}/{api}/v{r['latest']}/",
                             fetched=datetime.date.today().isoformat(), sha256=hashlib.sha256(body).hexdigest())
                print(f"   updated -> {new_name}")
    if update and drifted:
        (SPECS / "manifest.json").write_text(json.dumps(data, indent=2) + "\n")
    return 1 if drifted and not update else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--update", action="store_true", help="replace drifted bundled specs and the manifest")
    sys.exit(asyncio.run(main(ap.parse_args().update)))
