# unifi-mcp

An MCP server for managing UniFi deployments from Claude (or any MCP client).

- **Fleet view** across every console on your UniFi account, through the
  [Site Manager API](https://developer.ui.com/site-manager/v1.0.0/) at `api.ui.com`.
- **Per-console control** through the official
  [Network Integration API](https://developer.ui.com/network/v11.1.65/), reached either through the
  Site Manager **Connector** (`/v1/connector/consoles/{id}/network/integration/...`, no VPN needed)
  or directly on a local console (`https://<console>/proxy/network/integration/...`).
- **Read-only by default.** Write tools only exist when `UNIFI_ALLOW_WRITES=true`, and every write
  first returns a dry-run preview; nothing changes until the call is repeated with `confirm=true`.

## Tools

| Tool | What it does |
|---|---|
| `list_consoles` | Consoles with version, state, sites, device counts and whether the Connector can reach them |
| `list_cloud_sites` | Every site with device/client counts, offline devices, WAN issues (`problems_only`) |
| `list_cloud_devices` | Every device in the fleet; filter by console, status, product line, `needs_update` |
| `fleet_health` | One-call summary: disconnected consoles, problem sites, devices needing updates |
| `get_isp_metrics` | Per-site ISP latency/packet loss/uptime over 24h, 7d or 30d (`raw` for every period) |
| `api_key_info` | The Site Manager key's type, scopes, reachable API surfaces (and whether writes are allowed) and expiry (`/v1/whoami`) |
| `api_versions` | Spec versions the plugin is built against; `check_upstream=true` reports drift from developer.ui.com |
| `cloud_api_get` | Any read-only Site Manager path (e.g. `/v1/sd-wan-configs`) |
| `list_sites` | Network sites on one console |
| `list_devices`, `get_device` | Adopted devices; one device's details plus latest statistics |
| `list_pending_devices` | Devices waiting for adoption |
| `list_clients`, `get_client` | Connected clients |
| `find_client` | Where a machine is plugged in: console, site, **switch + port** (wired) or **AP + SSID** (wireless, with band/channel/signal/experience), by MAC(s), IP or name; searches a hint first, then remembered locations, `groups`-mapped consoles, then the fleet |
| `list_wireless_clients` | Connected wireless clients with **band (2.4/5/6 GHz)**, channel, signal, UniFi experience, AP and SSID; filter by `band`, `network` (VLAN name) or `ssid` |
| `list_events` | Diagnostic timeline: client **roam** (from-AP → to-AP), connect/disconnect, switch **port_up/port_down** (flapping), **lost_contact**, restart, STP — filter by `macs`, `kinds`, `hours` |
| `device_health` | Per device: CPU/RAM/temp/uptime; **switch** port errors/drops, STP-blocking, PoE faults; **AP** per-radio airtime, external interference, TX-retry %, client count; `problems_only` |
| `site_health` | Per subsystem (wan/www/wlan/lan): WAN latency and packet drops, throughput, device/client counts |
| `client_app_usage` | Per-client **DPI** application/category traffic by bytes, tied to the client (for auditing "which client used the most <app>"; data volume, not time) |
| `list_fixed_ips` | DHCP reservations (fixed IPs) and aliases on a site (classic controller API) |
| `set_client_reservations` | **Write**: fixed IPs and/or aliases for many clients at once; whole batch validated first; dry-run until `confirm=true` |
| `list_switch_ports` | One switch's ports: link, name, profile, native/tagged VLANs, PoE, uplink/LAG, downstream UniFi devices and the client MACs on each port |
| `set_switch_ports` | **Write**: port name, native VLAN, tagged VLANs, port profile, PoE auto/off; refuses uplink/LAG/device-feeding ports; dry-run until `confirm=true` |
| `list_ap_radios` | One AP's radios per band: stored settings (channel, width, tx power mode/dBm) and live channel, tx power, clients, airtime |
| `set_ap_radios` | **Write**: per band (2.4/5/6) tx power (auto/high/medium/low or dBm), channel, width; other bands written back as stored; dry-run until `confirm=true` |
| `list_ap_neighbors` | Which APs each AP hears (classic `stat/rogueap`): own vs foreign, channel, signal dBm, same-channel flag; site summary + `loudest_own_aps` for power/channel tuning |
| `list_site_config` | networks, wifi, firewall-policies/zones, acl-rules, dns-policies, wans, vpn-servers/tunnels, vouchers, radius-profiles, device-tags, LAGs, switch stacks, traffic-matching-lists |
| `network_api_endpoints`, `network_api_describe` | Search the bundled Network API spec; show parameters and request body schema |
| `network_api_request` | Call any Network API path (GET runs; other methods are gated writes) |
| `restart_device`, `power_cycle_port`, `set_guest_access`, `create_vouchers` | Curated writes (only with `UNIFI_ALLOW_WRITES=true`) |
| `protect_list_cameras` | Protect cameras with state and which smart detections (incl. license plates) are supported/enabled |
| `protect_list_devices` | NVRs, sensors, lights, chimes, viewers, liveviews, sirens, relays, alarm hubs, users, Identity users, external arm profiles, ... |
| `protect_camera_snapshot` | Current still image from a camera |
| `protect_events` | Event history (motion, smart detections, rings, ...) for a day or the last N hours, in the NVR's timezone |
| `protect_license_plates` | Plates read by LPR cameras for a day or window: per-plate sightings plus every detection |
| `protect_get` | Full record of one camera, light, sensor, siren, relay, ... by name or id |
| `protect_app_info` | Protect application version (next to the spec version the plugin is built against) |
| `protect_camera_streams` | A camera's RTSPS stream URLs per quality (the URLs are credentials) |
| `protect_api_endpoints` / `protect_api_describe` | Search the bundled Protect spec; parameters and body schema of one operation |
| `protect_ptz` | *(write)* PTZ: go to a preset (−1 = home), start/stop a patrol |
| `protect_set_camera_streams` | *(write)* Create or delete RTSPS streams per quality |
| `protect_update_device` | *(write)* PATCH settings on a camera, light, sensor, siren, relay, chime, viewer, live view, ... |
| `protect_sound` | *(write)* Siren play (5/10/20/30 s) / stop / test sound; speaker stop siren / test sound |
| `protect_output` | *(write)* Relay output on/off (pulse) or alarm-hub output trigger — can open gates/doors |
| `protect_alarm` | *(write)* Alarm Manager: arm/disarm, set the current arm profile, arm/disarm an external profile |
| `protect_pos_transaction` | *(write)* Record a POS sale/refund as a camera event (overlay on footage) — for testing POS integrations |
| `protect_talkback_session` | *(write)* Open a talkback session: stream URL + audio format |
| `protect_api_request` | Any official Protect API path (writes gated) or a read-only internal Protect path |
| `innerspace_floor_plans` | InnerSpace floor plans: floor number, scale, real size in metres |
| `innerspace_device_positions` | APs/switches on the plans in metres (height, azimuth, mount, status) + each AP's nearest APs on the same floor |
| `innerspace_unplaced` | Managed APs/switches not placed on any floor plan |
| `innerspace_floor_plan_image` | The floor plan image |
| `innerspace_api_request` / `innerspace_api_endpoints` | Any InnerSpace GET (e.g. `/v1/project?mode=2D`); list of operations |
| `mobility_workspaces` | UniFi Mobility workspaces (Mobile Routers UMR / UMR Ultra), optionally with admins |
| `mobility_devices` / `mobility_device` | Mobile Routers in a workspace; one router's WAN, cellular, Wi-Fi, VPN, firewall, plan, GPS, clients |
| `mobility_api_endpoints` | Operations in the bundled Mobility spec |
| `mobility_update_device` | *(write)* Rename, LAN/DHCP settings, Wi-Fi SSID + password (password masked in the dry-run) |

`console=` accepts a `consoles.yaml` alias, a console hostname (a unique partial match is fine) or a
Site Manager host id. `site=` accepts a site name, internal reference or id, and can be omitted when
the console has a single site. List filters use the Network API filter syntax, e.g.
`state.eq('OFFLINE')`.

## Install (Claude Code plugin — recommended)

In a Claude Code session:

```
/plugin install unifi --marketplace troymroberts/unifi-mcp
```

(or `/plugin marketplace add troymroberts/unifi-mcp` then `/plugin install unifi@unifi-mcp` on older
versions). Claude Code prompts for the settings below when the plugin is enabled; keys are masked and
kept in its secure credential store, not in plain-text config. Change them later under `/plugin` >
Installed > unifi > Configure options. Requires [uv](https://docs.astral.sh/uv/) on your PATH.

| Prompt | Notes |
|---|---|
| Site Manager API key | unifi.ui.com > API. A personal key reaches only the consoles you own; an **organization key** reaches every console in the organization. |
| Allow changes | Off by default. Exposes write tools; each write still needs `confirm=true`. |
| Local console URL / API key | Optional, for a console reached on the LAN (UniFi Network > Settings > Control Plane > Integrations). Available as `console="home"`. |
| Default console | Optional; used when a call omits `console=`. |

## Manual setup (any MCP client)

```bash
claude mcp add unifi --scope user -- uv run --directory /path/to/unifi-mcp unifi-mcp
```

Put keys in `~/.config/unifi-mcp/secrets.env` (`chmod 600`), one `KEY=value` per line, rather than in
the client config. More consoles can be aliased in `~/.config/unifi-mcp/consoles.yaml`
(see `consoles.example.yaml`).

| Variable | Purpose |
|---|---|
| `UNIFI_SM_API_KEY` | Site Manager key (fleet tools and Connector access) |
| `UNIFI_ALLOW_WRITES` | `true` to expose write tools (default off) |
| `UNIFI_LOCAL_URL`, `UNIFI_LOCAL_API_KEY` | One local console, available as `home` (`UNIFI_LOCAL_NAME` renames it; `UNIFI_LOCAL_VERIFY_SSL=true` to verify its certificate) |
| `UNIFI_CONSOLES_FILE` | Alias file (default `~/.config/unifi-mcp/consoles.yaml`) |
| `UNIFI_SECRETS_FILE` | Key file (default `~/.config/unifi-mcp/secrets.env`) |
| `UNIFI_DEFAULT_CONSOLE` | Console used when a call omits `console=` |
| `UNIFI_TIMEOUT` | HTTP timeout in seconds (default 30) |

## Reservations and names: `list_fixed_ips`, `set_client_reservations`

The Integration API cannot read or set a client's fixed IP or alias, so these use the classic `rest/user` and
`rest/networkconf` routes through the Connector (like `find_client`). `set_client_reservations(items=[{"mac": "...",
"ip": "10.1.1.20", "name": "Lane 3"}, ...])` picks the network whose subnet holds each IP (or `network=`), checks the
whole batch (IP inside the subnet, not the gateway/broadcast, not reserved for another MAC, no duplicate IPs or MACs)
and writes nothing if any item fails. It returns the plan as a dry run until `confirm=true`, and needs
`UNIFI_ALLOW_WRITES=true`. `"clear_fixed_ip": true` removes a reservation. A fixed IP may lie outside the DHCP range;
clients pick it up at their next DHCP request.

## Finding a client: `find_client`

`find_client(macs=[...], ip=, name=, console=, site=, group=, search_fleet=true)` returns every match with the
console, site, client details and either `switch {name, model, mac, port, depth}` or
`access_point {name, model, mac, ssid}`.

- **Switch ports** come from the classic controller API (`/network/api/s/<site>/stat/sta`), which the api.ui.com
  Connector proxies with the same Site Manager key. The official Integration API only gives a client's uplink
  device, so if a console refuses the classic API the result falls back to that (switch/AP name, `port: null`).
  The classic API is undocumented and could change.
- **Search order**: the `console`/`site` hint (e.g. the last-seen site stored in an asset inventory), locations
  found earlier in this session, consoles whose `consoles.yaml` entry lists `group` under `groups`, then every
  owned, connected console (4 at a time). A hit in an earlier step skips the rest.
- Only **currently connected** clients are listed by UniFi. Pass all of a machine's MACs (docks, Wi-Fi, USB NICs);
  Windows may use a random per-network Wi-Fi MAC. `sw_depth` > 1 means the client sits behind another switch.

## Limits worth knowing

- Protect's official API has no event history, so `protect_events` and `protect_license_plates`
  read Protect's internal API (`/protect/api/events`). The cloud Connector forwards it with the
  Site Manager key; it is undocumented and can change between Protect versions. Plate text and
  sightings are personal data: use them within the monitoring scope agreed for each site.

- Connector: 100 requests/minute per console (the client paces itself and retries 429s),
  25 s per request, 10 MB per response. A console that does not answer in time returns
  `408 DeviceTimeout`; a local alias is the fallback.
- Only connected UniFi OS consoles with firmware >= 5.0.3 are reachable through the Connector.
- `/v1/isp-metrics` covers all sites at once (hundreds of KB raw); the tool summarizes by default.

## Development

```bash
uv sync
uv run pytest
```

## API versions

The plugin is built against these UniFi API specs (bundled in `src/unifi_mcp/specs/`, recorded with
fetch date and sha256 in `specs/manifest.json`):

| API | Built against | Fetched | Used for |
|---|---|---|---|
| [Network Integration](https://developer.ui.com/network/v11.1.65/) | **11.1.65** (was 10.6.106 until 0.11.0) | 2026-12-29 | per-console tools, `network_api_*` |
| [Site Manager](https://developer.ui.com/site-manager/v1.0.0/) | **1.0.0** | 2026-12-29 | fleet tools, `cloud_api_get`, `api_key_info` |
| [Protect Integration](https://developer.ui.com/protect/v7.4.120/) | **7.4.120** | 2026-12-29 | protect tools, `protect_api_endpoints`/`describe` |
| [InnerSpace Integration](https://developer.ui.com/innerspace/v1.3.23/) | **1.3.23** | 2026-12-29 | innerspace tools (read-only API) |
| [Mobility](https://developer.ui.com/mobility/v1.0.0/) | **1.0.0** | 2026-12-29 | mobility tools; Mobile Routers only, key needs the `mobility` scope |

Not covered by any published spec (can change without notice): the Network **classic** API
(`stat/*`, `rest/*`: radios, neighbours, port settings, reservations, health) and the Protect
**internal** API (events, licence plates).

Ubiquiti has changed the Site Manager spec without bumping 1.0.0 (adding `/v1/whoami`), so drift is
judged on the content hash as well as the version. To check:

```bash
uv run python scripts/check_api_drift.py           # report; exit 1 if anything drifted
uv run python scripts/check_api_drift.py --update  # replace drifted specs + manifest
```

or ask Claude for `api_versions(check_upstream=true)`. `developer.ui.com/<api>/` redirects to the newest
version, so no version numbers need to be supplied. After an update: run the tests, read the diff for
removed or changed operations the tools call, bump the version and note the new spec versions in the
CHANGELOG.
