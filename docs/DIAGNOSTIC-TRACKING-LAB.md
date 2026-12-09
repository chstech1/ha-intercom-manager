# Intercom diagnostic tracking — spare-speaker lab candidate

**Intercom Manager home-lab candidate 0.5.0b8 with Marlin’s R2 diagnostics and the local phone-audio controls.**

Use a separate Home Assistant test instance and the owner's spare speaker. Do not install these artifacts on the client's production Home Assistant or Living Room speaker. These logs start when this candidate is installed; they cannot reconstruct the missing historical 8:15 a.m. record.

## What is recorded

| Layer | Evidence |
| --- | --- |
| Home Assistant | Integration start/stop and HA stop requests, session IDs, UTC and monotonic timestamps, sampling gaps, task failures with exception type/errno/source file/function/line, persistence failures and dropped-event counts. Thirty-second HA process CPU/RSS/thread/file-handle and free-journal-disk snapshots, OS/kernel/Python/HA versions, integration source fingerprint, and detected UTC clock steps versus monotonic time. Exception messages and local variables are excluded. |
| Availability | A background check of every configured room about every five seconds, state changes immediately, and a heartbeat every 30 seconds. New `Intercom <room> status` entities follow the actual managed rooms in HA Recorder; the old legacy simulated-room entity is retained for its permission boundary. No browser has to remain open. |
| Network/transport | Authenticated endpoint connections/disconnections, native boot/connection identities, TLS verification codes, protocol rejection reasons, timeouts, clock freshness, uncertainty, media ages, queue losses and recovery phases. The speaker records Wi-Fi carrier/RSSI, IPv4/default gateway, network byte/drop/error counters and native listener/session counts. |
| Speaker/programs | OS boot ID and uptime, application/PulseAudio/network-monitor PID/start ticks, cumulative CPU ticks, RSS, thread/file-handle counts, memory/load, free data disk, application/init hashes at boot, kernel OOM/fault counters, native application error/fatal counters, monitor voice-restart/audio-reboot counters, transaction/lock/boot-authorization state. |
| Voice/sound | PulseAudio route, mute and volume state; physical source/sink and ALSA state plus hardware/application buffer pointers (progress counters); per-direction PCM peak, RMS, nonzero-frame and clipping summaries from media **already flowing in an authorized call**. No additional audio capture is started. Frame progress and levels are distinct evidence; neither is an acoustic acceptance claim. |
| Browser | Attempts before call admission, including HTTP refusal, hidden pages, missing audio support, microphone request/grant/denial/timeout, worklet/context/media/control failures and successful admission. Attempt IDs map to actual server call IDs. During a call, five-second scalar summaries include capture/render/drop counts, normalized capture peak, actual AudioContext sample rate/latencies, socket buffering, mute/track/output readiness, and reported echo/noise/gain settings. Client reports are labeled as such, permission-checked and rate-limited. No URL, user-agent string, microphone device label, token or exception text is sent. |
| Calls | Existing permission-filtered History plus journal `call.started` / `call.ended` rows, UTC start/end, call ID, room, type, session length, outcome and end/failure reason. Completed session length uses monotonic time when this process observed the start, so a clock correction does not corrupt duration. Length includes connection setup; it is not measured speech time. Interrupted calls retain an unknown end/duration rather than inventing a hangup time. |
| Logger health | HA queue/write/drop/rejection counters, retention/reset gaps, speaker sample age/staleness, missing snapshots and fixed speaker collection/write-failure codes. Speaker failure counters are RAM-backed so a full persistent disk can still be reported while RAM and SSH remain usable. |
| Deployment/recovery | Operation ID, action, stage, fixed reason and mutation state; polling failures and reserved-device skips. Existing enrollment, clock/identity checks and firmware admission remain enforced. |

`endpoint.disconnected` and `endpoint.reconnected` mark the authenticated intercom transport edges as Home Assistant sees them. Recovery includes the disconnect code and elapsed monotonic milliseconds. The speaker records `speaker.wifi_disconnected` and `speaker.wifi_reconnected` from WPA supplicant association events, with duration measured on the speaker. Wi-Fi events reach Home Assistant on the next successful collector poll and include the estimated source time.

Browser telemetry is best-effort. A closed/unauthenticated frontend, disconnected network or stalled control channel may prevent reporting. Missing events mean **unverified**, never “available.” Native fatal counters are not a C++ backtrace or core dump. Software-triggered reboots not using the explicit marker, abrupt power removal, hardware reset and kernel crash can still have an unknown cause. Independent UPS/power evidence is needed to positively identify power loss.

## Storage and time

- HA: `/config/intercom_tracking/<entry_id>/events.jsonl`, eight rotations, about 72 MiB total. Newlines contain structured metadata only; files are 0600 inside a 0700 directory. A single asynchronous executor writer keeps disk I/O out of audio processing. Every bounded batch is flushed/fsynced. Queue overflow, disk errors, corrupt lines and missing cursors are visible.
- Speaker: `/data/intercom-diagnostics/`, eight files of about 2 MiB each (about 16 MiB plus one-record rotation overhead), plus durable boot record and sequence. The frequent latest sample and collector error counters live in RAM at `/tmp/intercom-diagnostics/`. State changes are written when observed; continuous resource/network/audio-pointer counters are persisted with a heartbeat roughly once a minute, rather than forcing a flash write every five seconds. RAM-only samples refresh nominally every five seconds. Pulse queries have bounded waits, so an unresponsive audio server can stretch this interval. Files are root-private. No recordings, packet payloads, keys or credentials are collected.
- HA Recorder and the existing 30-day/default call history use their own configured retention. Diagnostic retention is **size-bounded**, not a guaranteed number of days; export before a long test overwrites older evidence. The report shows retention bounds, write/drop counters and oldest retained time.
- HA UTC is the observation clock. Speaker UTC is explicitly untrusted until independently established; each speaker event carries boot ID, uptime and sequence. HA maps same-boot events to an **estimated** source UTC with an uncertainty allowance. Queries include this estimated time as well as receipt time, so a network outage followed by delayed upload can be investigated. Old boots without a saved anchor remain `unmapped_boot`. The first observation after an HA restart is not proof that the intervening period was healthy.
- Collection is metadata-only and does not open the room microphone, grant call permission, start test sounds, reboot devices or clear locks. IP addresses and local identifiers in exported evidence are private operational metadata: keep exports private.

## Lab installation (manual, spare equipment only)

1. Preserve a backup of the **test** HA instance and identify the spare speaker by serial, firmware and pinned SSH host fingerprint. Establish its supported baseline using the repository's existing installation/adoption workflow and physical checkpoints; this diagnostic kit does not bypass that admission. Use its own enrollment and pairing; do not copy the client's private deployment directory or pairing files.
2. Install `intercom-ha-tracking-0.5.0b8-lab.zip` into the test HA configuration's `custom_components` directory, retaining the existing directory for rollback. Restart the **test** HA instance. It will start continuous room tracking; SSH speaker polling is off until specific enrolled device IDs are selected.
3. The speaker collector is a separate sidecar, not a firmware replacement. Copy `intercom-speaker-tracking-lab.tar.gz` to the **spare** over its verified management connection, unpack under `/tmp`, inspect `SHA256SUMS`, then run on that spare:

   ```sh
   cd /tmp/intercom-speaker-tracking
   sh install-local.sh EXPECTED_SPARE_SPEAKER_SERIAL
   ```

   The installer requires the exact hostname/serial, root and 48 MiB free space. It refuses existing collector/service files. It writes only `/data/intercom-diagnostics/collector.sh` and `/etc/init.d/S97intercom-diagnostics`; it does not modify S98, S99, the native executable, retained transaction engine or pairing. A mismatched or pre-existing sidecar needs explicit review rather than an automatic overwrite.
4. In the **test** HA authenticated WebSocket API, as an administrator, select only that already enrolled spare:

   ```json
   {"id":101,"type":"intercom_native/tracking_configure","speaker_device_ids":["SPARE_DEVICE_UUID"]}
   ```

   Device UUID is the deployment/room UUID, not the printed serial. The configuration is persisted. Every collection uses the saved host-key pin and enrollment; the collector must match the reviewed SHA-256. A missing collector is reported as `collector: missing`; an altered collector is refused. An update reservation pauses polling without changing installation state. Setting the list to `[]` disables SSH collection while retaining HA room/call evidence.
5. Open **Intercom Manager → Diagnostics** on the test HA to inspect `tracking`, recent events, configuration, health and persistence counters. The existing **History** page shows call start time and length. New real-room sensors appear in HA History. No frontend needs to remain open for background HA/speaker tracking.

## Stock 1.02.06 lab endpoint

An explicitly commissioned spare on the exact reviewed ThirdReality 1.02.06 application and startup checksums can run the Intercom lab endpoint from `/data/intercom-lab-runtime/`. The speaker boots its stock voice service first. When Home Assistant can reach the speaker, it verifies the enrollment and launcher over pinned SSH, issues a fresh boot-clock ticket, and starts the lab endpoint using the room's dedicated pairing. The launcher restores the stock service on exit. Home Assistant checks the device periodically and restarts the endpoint when the device is reachable and idle.

The private opt-in file is `/config/intercom_m3_poc_deployment/<entry_id>/<device_id>/stock-lab-runtime.json`. Schema 1 records `configuration_sha256`, `clock_floor_utc_us`, and `clock_generation` for the commissioned speaker. Enable it only after preparing the pinned launcher, application, private endpoint configuration and pairing for that speaker. Roll back by removing the opt-in first and then stopping the lab launcher through the verified management connection. The launcher returns control to the original stock voice service, and a reboot also starts stock voice.

The standard firmware replacement workflow continues to report `STOCK_FIRMWARE_LAB_ONLY` for this build. The persistent sidecar requires its separately commissioned files and a reachable Home Assistant instance. An available stock speaker can show offline in Intercom Manager while Home Assistant waits for its lab endpoint.

## Query a time window / export evidence

Administrator-only authenticated WebSocket command (timestamps must include an offset):

```json
{"id":102,"type":"intercom_native/tracking_query","after":"2026-12-08T08:00:00-05:00","before":"2026-12-08T08:30:00-05:00","limit":200,"room_id":"SPARE_DEVICE_UUID"}
```

The response contains events, retention coverage, invalid-line count, persistence health and `absence_means: unverified`. If `more` is true, repeat with the returned `next_cursor` object in a `cursor` field; do not paginate with the last timestamp because timestamps may repeat or move backwards. `cursor_found: false` means the retained window no longer contains that cursor. Events are ordered by journal sequence, with source/receipt timestamps available for correlation.

For a room that drops offline, export a few minutes on either side of the first `room.transition` with `reachable: false`. Compare the endpoint failure or reconnect reason with `speaker.poll_failed` and the speaker events that arrive after reconnection. An unchanged speaker boot ID with changed carrier or route points toward connectivity, while a changed voice-process identity on the same boot points toward an application restart. A changed boot ID establishes a reboot, not why it rebooted. Query the same time window without the room filter to include HA stop/start, clock, and resource events.

An offline copy of the HA journal can also be queried without credentials or any network connection:

```sh
python3 tools/query_tracking.py /path/to/copied/journal \
  --after 2026-12-08T08:00:00-05:00 --before 2026-12-08T08:30:00-05:00
```

Use `--calls-only` for call/attempt events, or `--room-id UUID` for one room. Copy the entire rotation set so the query has full retained coverage. Keep the original speaker journal/boot files with the HA export when diagnosing an offline interval; the HA collector catches up in bounded pages and logs rotation/reset gaps. Do not upload private operational evidence to the public repository.

## Spare-speaker test sequence

Record expected vs observed timestamps and keep one evidence export per case. These are **planned physical tests**, not completed acceptance.

1. **Baseline:** idle for at least ten minutes with all dashboards closed. Confirm the new room sensor and HA heartbeats continue. Verify process/OS boot IDs remain stable and persistence/drop counters stay zero.
2. **Real call:** make an owner-supervised microphone call in both directions, hang up, check UTC start/end and measured session length in History and the journal. Confirm levels distinguish normal speech, silence and browser soft mute without storing audio. Check physical microphone mute/unmute separately; confirm the normal indicator/permission behavior.
3. **Browser failure before admission:** use an HTTP test URL, deny microphone permission, hide the page and test an unsupported/blocked audio context. Verify the relevant attempt code is present even if no call enters History. Restore permissions for the next test.
4. **Wi-Fi later:** disconnect the spare's network, observe the HA transition and speaker carrier/route evidence, then reconnect. Check source-time estimates and catch-up gaps. Do not use the client's network for disruption.
5. **HA later:** stop the test HA, reboot the spare and let it wait. Start test HA and verify recovery, HA session boundaries and speaker uptime mapping. Do not clear locks to make the result pass.
6. **Application-only failure:** with a prepared recovery path on the spare, stop/crash only the native application. Compare changed application PID/start ticks with unchanged OS boot ID, audio server state and recovery events. Treat a failed recovery as evidence and preserve it.
7. **Software reboot:** on the spare, explicitly record the requested reboot, then reboot it:

   ```sh
   sh /data/intercom-diagnostics/collector.sh mark-reboot && sync && reboot
   ```

   The collector itself never issues reboot. Verify the marker, changed boot ID, ordered sequence and recovered availability.
8. **Power removal:** physically unplug/replug only the spare. Confirm new OS boot ID, retained previous boot evidence, unknown/unobserved cause, partial-tail tolerance, and eventual recovery when Wi-Fi/HA are available. Do not label this as a positively detected power outage merely from a missing stop event.
9. **Logger/storage failure:** use the offline fixture or an isolated lab filesystem to deny a journal write, remove a RAM snapshot, and stall collection. Verify fixed write-failure codes, missing/stale status, recovery after storage returns and explicit evidence gaps. Do not fill the speaker's root filesystem or the production HA disk to test this. Test HA clock correction separately; call duration must remain monotonic.
10. **Soak:** 48–72 hours with intermittent calls; export before rotating evidence. Inspect CPU/load, memory, native fault counts, clock/media ages, silent/nonzero levels and delayed recovery. Verify the collector is not materially degrading audio or filling flash.

## Rollback and limits

On the spare, the reviewed `uninstall-local.sh EXPECTED_SPARE_SPEAKER_SERIAL` stops/archives only the sidecar and keeps the collected journals. It does not erase native software or pairing. Restore the test HA component backup and restart the test instance to roll back HA code; preserve evidence first. Stop the sidecar before upgrading its collector because HA deliberately refuses an unexpected collector hash.

The audio-device paths/commands are based on the supported Third Reality Linux speaker. Missing facilities are reported as unknown/null. The shell collector is exercised with offline fixtures; actual BusyBox/PulseAudio behavior, flash write cost, resource use, power-cut resilience and spare-speaker audio acceptance still require the physical sequence above. Native application and paired firmware hashes remain those of b7; this candidate adds a separate diagnostic sidecar and HA instrumentation, not a newly certified native binary.

## Evidence outside this build

The diagnostic revision adds the missing resource, clock, build, browser audio and logger-health evidence. It still cannot observe every fault from inside the same failed machine:

- **Power:** a new boot ID proves a reboot, not its electrical cause. Preserve independent UPS/smart-outlet or power-monitor events; use a separately powered observer when power-loss attribution matters.
- **Wi-Fi/router:** speaker RSSI/carrier/IP/route and error counters describe its view. AP association/disassociation reasons, DHCP lease conflicts, router/firewall drops and VPN outages require the corresponding infrastructure logs. Align their clocks and retain them with the same time-window export. This candidate does not collect router credentials or change network configuration.
- **Actual sound:** valid packets, advancing ALSA pointers and nonzero levels cannot prove the loudspeaker was audible or the microphone capsule captured the intended source. Use the supervised physical tone-and-capture test on the spare, with a known signal and expected frequencies, plus a human listening check where needed. Routine logs retain scalar levels only.
- **Native crash details:** native/kernel counters and process identities help separate restart, OOM and network failure. Full C++ stack traces require a matching-symbol crash build or a device-supported core dump; neither is included in this sidecar. Do not infer an exact crash reason from an aggregate error counter.
- **Failure of both collectors:** local journals cannot report their own total CPU/power/storage failure while it is happening. Missing intervals remain unknown. Retain an independent availability/power history if continuous external proof is required.

Size-bounded logs can rotate, RAM-only fault counts reset at reboot, and an abrupt power cut can lose recent unflushed speaker writes. Export the original rotation sets promptly when an incident occurs. Passing offline tests is preparation for the spare-speaker outage and soak sequence, not physical acceptance or permission to deploy.
