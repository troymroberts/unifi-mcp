# Changelog

## 0.13.0
InnerSpace (UniFi's floor-plan / RF-planning app) support, built against the InnerSpace Integration API 1.3.23
(bundled; `api_versions` now tracks it). The API is read-only: 6 GETs.
- `innerspace_floor_plans` (scale, size in metres), `innerspace_device_positions` (APs and switches placed on the plans,
  converted from pixels to metres with each plan's pixels-per-metre + origin; AP height/azimuth/mount/status; nearest
  APs on the same floor with distances), `innerspace_unplaced` (managed devices not on any plan),
  `innerspace_floor_plan_image`, `innerspace_api_request` (any GET, e.g. `/v1/project`) and `innerspace_api_endpoints`.
- The api_versions drift test now covers every API in the manifest.

UniFi Mobility support (API 1.0.0, bundled and tracked): cloud API on api.ui.com for UniFi Mobile Routers (UMR,
UMR Ultra) in Mobility workspaces. Cellular backup units adopted in UniFi Network (U-LTE, 5G Max) are not part of it.
The API key needs the `mobility` app scope (`write:mobility` for changes).
- `mobility_workspaces` (+ admins), `mobility_devices`, `mobility_device` (WAN, cellular signal/ISP/data usage, Wi-Fi,
  VPN, firewall rules, subscription, GPS; optional clients), `mobility_api_endpoints`.
- Write (gated, dry-run then confirm): `mobility_update_device` - rename, LAN/DHCP, Wi-Fi SSID + password; the
  password is masked in previews and results.
- `SiteManagerAPI.request()` for non-GET cloud calls.

## 0.12.0
Protect tools built out against the official Protect Integration API 7.4.120 (bundled in 0.11.0).
- Read: `protect_get` (one camera/light/sensor/siren/relay/... by name or id), `protect_app_info` (Protect version
  vs the spec we build against), `protect_camera_streams` (RTSPS URLs per quality; they are credentials),
  `protect_api_endpoints` / `protect_api_describe` (search the bundled Protect spec, like the Network ones).
  `protect_list_devices` gains `ulp-users` (UniFi Identity users) and `external-arm-profiles`.
- Write (only with `UNIFI_ALLOW_WRITES=true`; dry-run, then `confirm=true`): `protect_ptz` (preset / patrol),
  `protect_set_camera_streams` (create/delete RTSPS), `protect_update_device` (PATCH settings), `protect_sound`
  (sirens play/stop/test, speakers stop/test), `protect_output` (relay on/off/pulse, alarm-hub trigger),
  `protect_alarm` (arm/disarm, current profile, external profiles), `protect_pos_transaction` (record a sale/refund
  as a camera event), `protect_talkback_session`. Inputs are validated before any API call.
- Not wrapped on purpose: `disable-mic-permanently` (irreversible), file uploads, the WebSocket `subscribe/*` feeds
  (live only, no history) and the Alarm Manager webhook; `protect_api_request` still reaches them.
- `spec.search` / `spec.describe` take `api=` (network, protect).

## 0.11.0
API versions are now tracked.
- Built against **Network Integration API 11.1.65** (was 10.6.106), **Site Manager 1.0.0** (re-fetched; it gained
  `/v1/whoami` without a version bump) and **Protect Integration 7.4.120** (newly bundled, reference only).
  `specs/manifest.json` records version, docs URL, fetch date and sha256 for each; README lists them.
- 10.6.106 → 11.1.65 is additive: 6 new Hotspot guest operations (list/get guests, end access singly or by
  filter, issue/revoke a personal Wi-Fi password); `txPowerMode` now in the radio overview (AUTO/LOW/MEDIUM/HIGH/
  CUSTOM/DISABLED); 900 MHz (802.11ah) radios; `WAN` network references; firewall policies gain `reportFlowEnabled`
  and a DOMAIN source filter (up to 10,000 domains); `voucherId` on guest authorisations. Nothing removed; the
  operations the tools call only gained response fields.
- New `api_versions` tool: the versions built against; `check_upstream=true` fetches the current specs from
  developer.ui.com (which redirects to the newest version) and reports drift: new version, or same version with
  changed content, with operations/schemas added, removed or changed.
- New `scripts/check_api_drift.py` (report, or `--update` to refresh specs + manifest).
- New `api_key_info` tool: Site Manager `GET /v1/whoami` — key type, scopes, reachable surfaces (and whether writes
  are allowed) and `expires_in_days`.

## 0.10.2
- `list_ap_neighbors`: every neighbour now has `last_seen` (UTC) and `age_s` (seconds since the AP last heard it),
  from classic `last_seen` (epoch seconds or milliseconds) or `age`. New `max_age_s` filter keeps only recently heard
  neighbours — entries linger in `stat/rogueap` after a network goes quiet (seen live after a printer's Wi-Fi
  Direct was switched off), so stale rows no longer look like live interference.

## 0.10.1
- `list_ap_radios` / `set_ap_radios`: fall back to the `stat/device` record (which carries `radio_table`) when the
  console answers `GET rest/device/<id>` with 400/404/405 — seen live through the Connector, where every call
  failed with "HTTP 404" before anything was written. Writes still `PUT rest/device/<id>`.
- Known limitation (`list_ap_neighbors`): live controllers omit your own adopted APs from `stat/rogueap`, so
  `same_channel_own` / `loudest_own_aps` stay empty there; foreign interference is reported correctly.

## 0.10.0
- `list_ap_neighbors` (read-only): the neighbouring BSSIDs each AP hears, from classic `stat/rogueap`, with SSID,
  band, channel, signal (dBm; UniFi's SNR-style `rssi` converted when `signal` is absent) and whether it is on the
  AP's own channel. Own APs are recognised from every adopted AP's `vap_table` BSSIDs (`own_ap` = device name);
  Ubiquiti BSSIDs broadcasting one of your SSIDs but not adopted are `likely_own`; the rest are `foreign`. With
  `device`: that AP's neighbours, strongest first. Without: per-AP same-channel own/foreign counts and the
  strongest, plus `loudest_own_aps` (your APs heard on the same channel by the most other APs, and how loudly) —
  the candidates for lower transmit power or a different channel. Filters: `band`, `same_channel_only`,
  `min_signal`.

## 0.9.0
AP radio settings (classic `rest/device` `radio_table` via the Connector; the Integration API can only restart
an AP).
- `list_ap_radios`: one AP's radios per band with the stored settings (channel, `ht` width, `tx_power_mode`,
  `tx_power`) and live values from `stat/device` (channel, tx power dBm, clients, airtime).
- `set_ap_radios`: per band (2.4/5/6) transmit power (`auto`/`high`/`medium`/`low` or custom dBm 1-30), channel
  (`auto` or a channel valid for the band) and width (per-band allowed MHz). Writes the AP's full `radio_table`
  with only the named bands changed; whole batch validated first; the plan shows each radio's stored entry so
  field names can be checked on a live controller before the first write; dry-run until `confirm=true`, needs
  `UNIFI_ALLOW_WRITES=true`.

## 0.8.1
- `set_switch_ports` no longer writes `setting_preference`. Live validation showed controllers keep `"auto"` on
  ordinary ports that carry a manual native VLAN, so the field is not a profile-vs-manual switch; 0.8.0 set
  `"manual"`/`"auto"` and would have changed an unknown setting. A profile now replaces per-port VLAN fields and
  manual VLANs drop a profile, without touching `setting_preference`. (`list_switch_ports` verified live.)

## 0.8.0
Switch port settings (classic `rest/device` port overrides via the Connector; the Integration API can only
power-cycle a port).
- `list_switch_ports`: one switch's ports with link/speed, name, profile, native network (VLAN), tagged VLANs
  (all/none/custom + excluded), PoE mode/watts, uplink/LAG flags, UniFi devices fed from the port, and the client
  MACs learned on each port (spot an unmanaged switch behind an access port).
- `set_switch_ports`: name, native VLAN (network name, VLAN id or id), tagged VLANs (`all`, `none` or a list of
  networks), port profile, PoE `auto`/`off` for several ports of one switch. Whole batch validated first; refuses
  the switch's uplink, LAG members and ports feeding adopted UniFi devices for VLAN/profile/PoE-off changes; the
  plan shows the clients each change affects; dry-run until `confirm=true`, needs `UNIFI_ALLOW_WRITES=true`.
  Writes the device's full `port_overrides` list with only the requested ports changed.

## 0.7.0
Client DHCP reservations and aliases (classic `rest/user` via the Connector; the Integration API has no
fixed-IP or client-name write). Originally the 0.5.0 `feat/client-reservations` branch, rebased onto 0.6.2.
- `list_fixed_ips`: DHCP reservations (fixed IPs) and aliases on a site, from the classic `rest/user` + `rest/networkconf`
  (the Integration API does not expose them).
- `set_client_reservations`: set fixed IPs and/or aliases for many clients in one call (create the client record when the
  MAC is unknown). Validates the whole batch first (IP in the network's subnet, not gateway/broadcast, not reserved for
  another MAC, not leased right now to another connected device, no duplicates) and writes nothing if any item fails; dry-run plan until `confirm=true`, needs
  `UNIFI_ALLOW_WRITES=true`. Fixed IPs may sit outside the DHCP range (verified on UniFi OS Server 5.1).

## 0.6.2
- `device_health`: SFP/SFP+ DDM optics. A flagged SFP port now carries an `sfp` block (rx/tx optical
  power, temperature, vendor, whatever `sfp*` fields the firmware reports); `include_sfp=true` adds every
  SFP port's optics as `sfp_ports`. Isolates a fibre/connector fault (low Rx power, or low far-end Tx)
  from a failing transceiver (abnormal local Tx) without a site visit. DAC/non-DDM optics report little.

## 0.6.1
Fixes from live validation against a real controller:
- `device_health` no longer flags a port for `rx_dropped`/`tx_dropped` alone — UniFi counts normal flooded
  broadcast/multicast frames there, so almost every access port was being reported. Only real errors,
  STP-blocking and PoE faults are flagged now.
- Satisfaction/experience of `-1` (UniFi's "not computed") is reported as absent instead of a `-1` score,
  in `device_health` radios, `list_wireless_clients` and `find_client`.
- `client_app_usage` gives a clearer note when DPI is reachable but returns nothing ("enable Deep Packet
  Inspection and DPI stats on the site").

## 0.6.0
Wi-Fi + infrastructure diagnostics (all classic-API via the Connector; a console that only answers the
Integration API gets a note instead of data). Version 0.6.0 to avoid colliding with the 0.5.0
`feat/client-reservations` branch — reconcile at merge.
- `find_client`: wireless hits now include `band_ghz` (2.4/5/6), `channel`, `signal_dbm` and UniFi
  `satisfaction` on the access_point.
- `list_wireless_clients`: connected wireless clients with band/channel/signal/experience, filterable by
  `band` (2.4/5/6), `network` (VLAN-name substring) or `ssid` — e.g. "which clients are on 2.4 GHz on the
  voice VLAN".
- `list_events`: diagnostic timeline from `stat/event` — roam (from-AP → to-AP, channel/radio), connect,
  disconnect, switch `port_up`/`port_down` (flapping), `lost_contact`, `restart`, `stp`; device/AP names
  resolved; filter by `macs`, `kinds`, `hours`.
- `device_health`: per-device from `stat/device` — CPU/RAM/temp/uptime/firmware; switch ports with
  errors/drops, STP-blocking or PoE faults; AP per-radio airtime, external interference, TX-retry % and
  client count; `problems_only`.
- `site_health`: `stat/health` per subsystem — WAN latency/drops, throughput, device/client counts.
- `client_app_usage`: per-client DPI (`stat/stadpi`) application/category traffic by bytes, tied to the
  client (for "which client used the most <app>"). DPI reports data volume, not time-on-app; app/category
  ids plus any name the controller supplies.
- Note: `device_health`/`site_health`/`client_app_usage` parse classic schemas defensively (missing fields
  are omitted) and should be sanity-checked against a live controller; app-id→name and a per-app usage
  timeline are follow-ups.

## 0.4.0
- `find_client`: locate a client by MAC(s), IP or name down to the switch port (classic `stat/sta` via the
  Connector) or AP + SSID, falling back to the Integration API's uplink device. Hint-first search
  (console/site), remembered locations, `groups` mapping in consoles.yaml, then the fleet.

## 0.3.0

- UniFi Protect: `protect_list_cameras`, `protect_list_devices`, `protect_camera_snapshot`,
  `protect_events`, `protect_license_plates`, `protect_api_request`.
- Event and plate history read Protect's internal API through the Connector, windowed by day or hours
  in the NVR's own timezone.
- Protect writes use the same gate as Network writes (flag + dry-run + `confirm=true`).

## 0.2.0

- Installable as a Claude Code plugin (`/plugin install unifi --marketplace troymroberts/unifi-mcp`);
  Claude Code prompts for the Site Manager key, optional local console and write permission, and keeps
  keys in its secure store.
- One local console can be configured from env (`UNIFI_LOCAL_URL` / `UNIFI_LOCAL_API_KEY`) as `home`.
- Keys can be kept in `~/.config/unifi-mcp/secrets.env` instead of the MCP client config.

## 0.1.0

- Fleet tools over the Site Manager API: `list_consoles`, `list_cloud_sites`, `list_cloud_devices`,
  `fleet_health`, `get_isp_metrics` (summarized per site), `cloud_api_get`.
- Per-console Network API tools through the cloud Connector or a local console: sites, devices
  (with statistics), pending devices, clients, and site configuration listings.
- Generic `network_api_request` with spec search (`network_api_endpoints`, `network_api_describe`)
  from the bundled Network 10.6.106 OpenAPI spec.
- Writes off by default; with `UNIFI_ALLOW_WRITES=true`: `restart_device`, `power_cycle_port`,
  `set_guest_access`, `create_vouchers`, plus non-GET `network_api_request`, all dry-run until
  `confirm=true`.
- Console aliases in `consoles.yaml`, name/partial-name console and site resolution, per-console
  rate limiting with 429 retry, actionable 403/408 messages.
