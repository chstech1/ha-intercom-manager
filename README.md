# Intercom Manager

**0.5.0b7 recovery update:** preserves and recovers abandoned startup locks, reconciles interrupted boot attempts, and continues retrying when Wi-Fi or Home Assistant starts later. Existing speaker pairing and the native voice application are retained. Home Assistant must restart after updating the integration. Existing speakers also need the matching `S98intercom-recover` hook applied through the verified SSH maintenance path; a HACS download alone does not update that speaker file.

## Recovering an offline room

1. Open **Intercom Manager → Speakers**, select the speaker, choose **Check operation result**, and reload status. This verifies the installed firmware and pairing, refuses a live operation or pending software transaction, and reconciles only a matching abandoned boot attempt. Private identities are never replaced by recovery.
2. The background worker also checks retained installations every 30 seconds. After Wi-Fi, the speaker or Home Assistant returns, allow a bounded connection attempt to finish and check **Overview** for **Available**. A stopped paired application receives fresh authorization from Home Assistant before starting.
3. Verify with **Call → select the room → Diagnostics and connection test → TEST connection (silent uplink)**, then **HANG UP**. This tests real transport without opening the browser microphone; it does not prove audible speech.
4. If the result remains **transport failed**, check power and Wi-Fi. A reachable IP is insufficient when SSH or the voice application is unresponsive. The updated speaker boot hook preserves abandoned locks at boot and keeps Wi-Fi/SSH booting if transaction recovery fails.
5. If identity, pairing, an active lock or an interrupted firmware transaction cannot be verified, preserve it for review. Do not delete `.storage`, change keys, re-pair the speaker or force a pending transaction as an offline-room workaround.

For an existing installation, back up the HA component and the old speaker boot hook before maintenance, apply the matching recovery release to both sides, restart Home Assistant, then verify a speaker restart and the silent test above. Keep the retained device journal/engine and native application unchanged. Roll back the boot hook from the maintenance backup if the new hook cannot be verified. The HA-side backup or prior HACS version provides the component rollback.

Automatic recovery tests cover stale/live process owners, missing temporary stages, changed pairing refusal, delayed network retries and failed journal recovery without stopping management boot. Physical power removal and all Wi-Fi arrival orders still need supervised acceptance; software fixtures are not power-loss proof.


**0.5.0b4 development prerelease:** adds SSH pairing adoption for the exact supported stopped speaker without the previous Home Assistant credentials or a user-supplied backup. It preserves the installed firmware and snapshots the actual protected pairing files before replacing them, even when they differ from an old journal snapshot. See [adoption scope and test results](ADOPTION-DEVELOPMENT.md). Live adoption and a bounded authenticated listen-only transport test succeeded; physical sound and reboot/power-loss acceptance remain pending. The 0.4.10 installation and firmware-update limitations documented below remain applicable to those actions.

Version 0.5.0b6 adds compact dashboard call controls: green Call while idle, red Hangup during a call and a Mute/Unmute button. Add `/intercom_m3_poc/cards.js?v=0.5.0b8-tracking-r2-home-lab` as a JavaScript module resource and use `custom:intercom-room-card` with `device_id` and `compact: true`. Calls retain the existing authenticated media path and microphone cleanup.

The phone audio patch adds **Audio settings** to the call card. **Phone microphone** controls how loud the caller sounds to the room. **Room microphone level** controls how loud the room sounds to the caller. Both apply during a call and are saved in that browser. On Chromium browsers for Android, **Phone audio** defaults to **Loudspeaker**; choose **System default** before calling if you hear echo or want the usual phone routing. During an Android call, **Try media player** switches the incoming audio to a browser media element. **Use original player** switches back. For this patched build, use `/intercom_m3_poc/cards.js?v=0.5.0b8-tracking-r2-home-lab` as the dashboard resource.

Home Assistant integration with a sidebar for room enrollment, permissions, calls, announcements, history and diagnostics.

**Development alpha 0.4.10 · Apache-2.0.** Repository: [chstech1/ha-intercom-manager](https://github.com/chstech1/ha-intercom-manager). This candidate is prepared for HACS custom-repository installation; physical acceptance remains pending.

Version 0.4.10 prepares a bounded same-call recovery after a native peer close near a physical mute transition. Each later recovery requires sustained healthy media progress followed by a newly observed physical mute edge; a fresh device connection must pass its own checks and indication. If recovery cannot be proven safe, the caller can retry the call. Physical acceptance remains pending.

Version 0.4.9 adds bounded server-side call diagnostics for administrators. Version 0.4.8 publishes physical-mute changes during connecting and provides bounded browser watchdog diagnostics; physical verification remains pending. Version 0.4.7 handles bounded delayed clock replies and provides an explicit new-call retry after clock failure; physical verification remains pending. Version 0.4.6 addresses pending-indication speaker progress and browser playback watchdog transitions; physical verification remains pending. Version 0.4.5 extends private enrollment lifetime and retains committed startup authority for the matching installation. Version 0.4.4 adds room selection and automatic unmute recovery. Clock failure analysis and physical acceptance remain open. Version 0.4.3 adds descriptions for the existing Home Assistant actions. Version 0.4.2 added standard subject and issuer key identifiers to newly issued enrollment certificates for strict TLS verification. It retains 0.4.1's nonce validation without jq regex support and kept all eight firmware files unchanged in 0.4.2. Existing identities require reviewed fresh paired enrollment; corrected end-to-end acceptance remains open.

## Call diagnostics

A Home Assistant administrator can open **Intercom Manager → Diagnostics** and refresh the report. `call_diagnostics` contains the most recent 100 calls, with at most 40 events per call. Events use server UTC receipt times and identify `server` observations separately from `client_reported` snapshots. Browser-reported build, progress and watchdog data are metadata, not proof of sound. The independent HA storage file is `intercom_m3_poc.call_diagnostics.<entry_id>` under `.storage`; it is separate from call history and is not removed by deleting history. Remove that specific file only when deliberately clearing diagnostics or removing the integration.

`diagnostic_persistence` reports loading, pending writes and storage failures. Writes are asynchronous and never delay audio cleanup; a sudden power loss, storage failure, or a browser report that never reaches HA can lose the latest events. Corrupt stored diagnostics are preserved and flagged rather than overwritten. After a browser disconnect or restart, only events already received and saved are available. Earlier 0.4.8 callers do not send routine snapshots, and the previously lost phone report cannot be recovered by this update. No audio, credentials, private keys, full URLs, raw client clock values or frame-by-frame data are recorded.

## Alpha requirements and limits

- Home Assistant Core 2026.10.0 or newer; older versions are unsupported. The current source uses Core's `probatio` validation library. Compatibility beyond the tested Core versions is unproved.
- HACS already installed and authenticated, plus trusted HTTPS access to Home Assistant for browser microphone use.
- A Home Assistant administrator for configuration and explicit room permissions for callers.
- Real audio requires the supported profile4 speaker, verified SSH identity, explicit room permissions and valid endpoint credentials. The package includes an eight-file public firmware kit. It contains no credentials or device-specific configuration.

The **Speakers** page implements preparation, preflight, install, update/rollback and removal controls for the experimental permanent alpha. Connection enrollment uses Home Assistant's private native options flow; passwords and generated trust stay outside the replaceable component tree. Installing the integration alone does not install or start speaker firmware. Physical deployment requires an explicitly reviewed development-device checkpoint; first-install and recovery acceptance remain open.

The permanent startup design waits for fresh authenticated Home Assistant time authority after boot or process replacement; it must not resume using an old authority record. New private device enrollment certificates last approximately ten years (3,653 days). Replace the paired enrollment through the installation workflow before expiry; it does not renew automatically. This device PKI is separate from browser-facing HTTPS. Whole-device M4A hardening, physical reboot/power-loss/recovery, overlap/AEC, additional models, remote/caregiver use, production readiness and live HACS install/update/rollback acceptance remain unproved. Offline tests are not physical installation acceptance.

Simulation permits interface preparation without a live speaker. Treat a room's reported availability as current status, not a guarantee of physical audio, microphone or indicator health. Assist setup is outside this package's installation procedure.

**Physical speaker installation is not yet a complete public self-service workflow.** Simulation and read-only speaker checks are available, but persistent actions require an exact action-bound physical checkpoint. This release does not provide a general checkpoint creator or a fully validated backup, managed-device transfer and recovery guide. The review checkbox does not supply that checkpoint. See [Installation](INSTALLATION.md), [Development](DEVELOPMENT.md), and [Testing](TESTING.md).

## Install through HACS

1. Back up Home Assistant and inventory any existing `custom_components/intercom_m3_poc` directory and Intercom Manager entry before adopting this package. Preserve the exact previous code and integration data; do not overwrite a manual installation without an agreed migration.
2. Open HACS, select the three-dot menu, then **Custom repositories**. Enter `https://github.com/chstech1/ha-intercom-manager`, choose **Integration**, then **ADD**.
3. Open **Intercom Manager** in HACS and download the reviewed version. HACS uses the standard `custom_components/intercom_m3_poc` repository tree; no manual ZIP extraction is required. Select the exact reviewed release rather than an unreviewed default-branch build.
4. Follow HACS's discovery/restart indication. A Core restart or integration reload can interrupt other household services. On a production server, stop here until the administrator explicitly approves the required operation. This package does not schedule or perform a Core/server restart.
5. In **Settings → Devices & services → Add integration**, select **Intercom Manager**. Choose explicit allowed users and at least one trusted HTTPS origin. Enter only the origin (scheme, host and optional port), without a path, query, fragment or credentials.
6. Open **Intercom Manager** in the sidebar. A new entry starts empty. Configure rooms, compatible speaker profiles and room permissions in the manager. Start with simulation. To prepare a speaker, use the integration's **Configure** options flow to enter its connection details and independently verified SSH fingerprint, then inspect **Speakers**. Preparation does not grant approval for physical installation. Device actions require their separate exact checkpoint.

The official [HACS custom-repository instructions](https://www.hacs.xyz/docs/faq/custom_repositories/) describe repository registration. This project does not require default-catalog submission.

## Updates and rollback

End active calls and make a backup before updating. Use HACS's repository download/version controls to install a reviewed release. Runtime code changes may require an explicitly approved Core restart or entry reload; do not assume replacing files updates loaded Python code. Verify the manager, room metadata, permissions, history and endpoint availability afterwards, then perform a bounded authorized call check.

For rollback, select the previous reviewed HACS release, restore its code and use its matching data backup if a schema migration is incompatible. Obtain approval for any disruptive operation. This package has not yet passed HACS installation, upgrade, persistence or rollback testing in a real lab.

## Owned additions and removal

The integration owns:

- `custom_components/intercom_m3_poc/`, installed and replaced by HACS;
- one Home Assistant config entry under domain `intercom_m3_poc`;
- the **Intercom Manager** sidebar panel at `/intercom-m3-poc` and frontend assets at `/intercom_m3_poc`;
- manager entities and the `intercom_m3_poc.room_call`, `intercom_m3_poc.hangup` and `intercom_m3_poc.announce` actions;
- integration Store records named `intercom_m3_poc.manager.<entry_id>` and, when applicable, the matching `.migration_backup` record.

Real endpoint trust files are supplied separately and may be outside this directory. Keep all user data and private trust outside the replaceable component tree. The package does not modify household YAML, dashboards, automations, other integrations or networking as an installation step.

Speaker enrollment, operation journals and generated private trust are stored under Home Assistant's protected integration data directory, separately from HACS-managed code. Keep this data in a protected backup. The public firmware kit is replaceable release content; copying a new kit does not activate it on a speaker.

To remove it, end calls, preserve any required history/metadata backup, then remove the Intercom Manager entry using **Settings → Devices & services**. Remove the downloaded integration through HACS. Entry removal and HACS removal do not promise erasure of manager Store records, trust files or device identity; inspect the addition inventory and arrange approved cleanup of only owned data. Removal does not restore or erase a speaker runtime. Allow any required approved restart to complete before declaring removal verified.

## Privacy and support

Do not attach private keys, certificates, tokens, complete configuration dumps, household IP addresses or conversation audio to public issues. Share minimal redacted diagnostics in [ha-intercom-manager issues](https://github.com/chstech1/ha-intercom-manager/issues).

Project-authored integration, frontend, helpers, tone and icon are licensed under [Apache-2.0](LICENSE). See [NOTICE.md](NOTICE.md) and [THIRD_PARTY.json](THIRD_PARTY.json) for upstream provenance and third-party license notices.

For source provenance, offline tests, and deployment limitations, see [SOURCE.md](SOURCE.md).


## Diagnostic tracking lab candidate

A separate, **not deployed** spare-speaker candidate adds continuous room, network, process, audio and call-lifecycle evidence. See [the lab runbook](docs/DIAGNOSTIC-TRACKING-LAB.md) for coverage, bounded retention, time-window queries, rollback and physical tests. Do not install it on a client production system before spare-speaker acceptance.
