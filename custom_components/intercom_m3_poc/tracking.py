"""Continuous metadata evidence. Never record media, credentials or exception text."""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import time
import traceback
import uuid
import platform
import resource
import shutil
import sys
from importlib import metadata

TOKEN = re.compile(r"^[A-Za-z0-9_.:@+-]{1,160}$")
KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
SECRET = re.compile(r"password|secret|token|certificate|private|credential|authorization|cookie|transcript|pcm|payload", re.I)
METRICS = {"uplink_frames", "downlink_frames", "stale_drops", "queue_drops", "simulation",
    "endpoint_sink_frames", "endpoint_capture_frames", "room_mic_muted", "endpoint_audio_prior_age_max_ms",
    "endpoint_audio_transit_age_max_ms", "endpoint_clock_uncertainty_ms", "endpoint_audio_stale_drops",
    "browser_uplink_age_max_ms", "endpoint_tx_queue_hold_max_ms", "browser_downlink_queue_hold_max_ms",
    "browser_downlink_age_max_ms", "browser_clock_rejected_samples", "endpoint_clock_rejected_samples",
    "browser_clock_rejected_uncertainty_max_ms", "endpoint_clock_rejected_uncertainty_max_ms"}
BROWSER_CODES = {"ATTEMPT", "SECURE_HTTPS_REQUIRED", "PAGE_HIDDEN", "AUTH_UNAVAILABLE", "AUDIO_UNSUPPORTED",
    "NO_ROOM", "ROOM_UNAVAILABLE", "AUDIO_CONTEXT_TIMEOUT", "MICROPHONE_REQUESTED", "MICROPHONE_GRANTED",
    "MICROPHONE_DENIED", "MICROPHONE_TIMEOUT", "MICROPHONE_UNAVAILABLE", "WORKLET_LOAD_TIMEOUT",
    "CAPTURE_RATE_UNSUPPORTED", "SILENT_INPUT_UNSUPPORTED", "CONTROL_TIMEOUT", "MEDIA_SETUP_TIMEOUT",
    "SUBSCRIBE_TIMEOUT", "NO_ACCEPTED_DESTINATIONS", "CALL_ABORTED", "ADMITTED", "ERROR"}


def clean(value, depth=0):
    """Only bounded structured metadata; strings cannot contain URLs or prose."""
    if depth > 7:
        raise ValueError("metadata_depth")
    if value is None or type(value) is bool:
        return value
    if type(value) in (int, float) and math.isfinite(value) and abs(value) <= 2**63:
        return value
    if type(value) is str and TOKEN.fullmatch(value):
        return value
    if type(value) is list and len(value) <= 64:
        return [clean(v, depth + 1) for v in value]
    if type(value) is dict and len(value) <= 64:
        result = {}
        for key, item in value.items():
            if not isinstance(key, str) or not KEY.fullmatch(key) or SECRET.search(key):
                raise ValueError("metadata_field")
            result[key] = clean(item, depth + 1)
        return result
    raise ValueError("metadata_value")


def fault(error):
    """Stack location/type/errno are useful; message, arguments and locals may be secrets."""
    frames = [{"file": re.sub(r"[^A-Za-z0-9_.-]", "_", Path(f.filename).name), "function": re.sub(r"[^A-Za-z0-9_]", "_", f.name),
               "line": f.lineno} for f in traceback.extract_tb(error.__traceback__)[-12:]]
    value = {"error_type": type(error).__name__, "frames": frames}
    if isinstance(error, OSError) and isinstance(error.errno, int):
        value["errno"] = error.errno
    if type(error).__name__ in {"EndpointEnded", "PreflightError", "DeploymentError", "MediaEnded", "Refused"}:
        code = str(error)
        if re.fullmatch(r"[A-Z0-9_]{1,80}", code):
            value["code"] = code
    if type(getattr(error, "verify_code", None)) is int:
        value["tls_verify_code"] = error.verify_code
    for attribute in ("library", "reason"):
        code = getattr(error, attribute, None)
        if isinstance(code, str) and re.fullmatch(r"[A-Z0-9_]{1,80}", code):
            value["tls_" + attribute] = code
    return value


def host_resources(root):
    root = Path(root)
    while not root.exists():
        root = root.parent
    usage = resource.getrusage(resource.RUSAGE_SELF)
    result = {"cpu_user_seconds": round(usage.ru_utime, 3), "cpu_system_seconds": round(usage.ru_stime, 3),
              "max_rss_kb": int(usage.ru_maxrss / 1024) if sys.platform == "darwin" else int(usage.ru_maxrss),
              "process_id": os.getpid(), "journal_free_bytes": shutil.disk_usage(root).free}
    if Path("/proc/self/status").is_file():
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                result["rss_kb"] = int(line.split()[1])
            elif line.startswith("Threads:"):
                result["threads"] = int(line.split()[1])
        result["fd_count"] = len(list(Path("/proc/self/fd").iterdir()))
    return result


def provenance():
    try:
        ha_version = metadata.version("homeassistant")
    except metadata.PackageNotFoundError:
        ha_version = "unknown"
    root = Path(__file__).parent
    build = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if (path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts
                and (path.suffix in {".py", ".js", ".sh"} or path.name == "manifest.json")):
            build.update(str(path.relative_to(root)).encode() + b"\0")
            build.update(hashlib.sha256(path.read_bytes()).digest())
    return {"integration_version": json.loads((root / "manifest.json").read_text())["version"],
            "integration_build_sha256": build.hexdigest(), "ha_version": ha_version,
            "python_version": platform.python_version(), "os": platform.system(),
            "kernel_release": re.sub(r"[^A-Za-z0-9_.+-]", "_", platform.release())[:160]}


def browser_audio(value):
    """Owner-bound scalar browser evidence. No device labels/IDs, URLs or audio arrays."""
    integers = {"capture_frames": (0, 2**53-1), "nonzero_capture_frames": (0, 2**53-1),
        "rendered_frames": (0, 2**53-1), "tx_drops": (0, 2**53-1), "rx_drops": (0, 2**53-1),
        "sample_rate": (0, 384000), "output_latency_ms": (0, 60000), "base_latency_ms": (0, 60000),
        "socket_buffer_bytes": (0, 2**32-1)}
    booleans = {"soft_muted", "track_enabled", "track_muted", "track_live", "echo_cancellation",
                "noise_suppression", "automatic_gain", "output_ready", "using_output_element"}
    if type(value) is not dict or not set(value) <= set(integers) | booleans | {"capture_peak", "input_kind"} or len(value)>24:
        return None
    for key, item in value.items():
        if key in integers:
            if type(item) is not int or not integers[key][0] <= item <= integers[key][1]:
                return None
        elif key in booleans:
            if item is not None and type(item) is not bool:
                return None
        elif key == "capture_peak":
            if type(item) not in (int, float) or not math.isfinite(item) or not 0 <= item <= 1:
                return None
        elif item not in ("microphone", "synthetic_silence", "unknown"):
            return None
    return clean(value)


class Journal:
    """One executor writer; bounded queue, private rotated JSONL and explicit gaps."""
    def __init__(self, root, *, max_bytes=8 * 1024 * 1024, backups=8, queue_limit=2048):
        self.root = Path(root)
        self.max_bytes, self.backups, self.queue_limit = max_bytes, backups, queue_limit
        self.pending = deque()
        self.recent = deque(maxlen=300)
        self.sequence = 0
        self.session = uuid.uuid4().hex
        self.dropped = self.rejected = self.write_failures = 0
        self.closed = False
        self.wake = asyncio.Event()
        self.writer = None

    def emit(self, kind, *, room_id=None, **data):
        try:
            details = clean(data)
            if room_id is not None:
                room_id = str(uuid.UUID(room_id))
            if not re.fullmatch(r"[a-z][a-z0-9_.]{0,63}", kind):
                raise ValueError("event_type")
            self.sequence += 1
            row = {"schema": 1, "utc": datetime.now(timezone.utc).isoformat(),
                   "monotonic_ns": time.monotonic_ns(), "ha_session": self.session,
                   "sequence": self.sequence, "source": "home_assistant", "event": kind,
                   "room_id": room_id, "data": details}
            if len(json.dumps(row)) > 12000:
                raise ValueError("event_size")
        except (ValueError, TypeError, OverflowError):
            self.rejected += 1
            return
        if self.closed:
            self.dropped += 1
            return
        if len(self.pending) >= self.queue_limit:
            self.pending.popleft()
            self.dropped += 1
        self.pending.append(row)
        self.recent.append(row)
        self.wake.set()

    def _paths(self, create=True):
        if create:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.is_symlink() or self.root.exists() and not self.root.is_dir():
            raise OSError("unsafe_tracking_directory")
        if create:
            self.root.chmod(0o700)
        paths = [self.root / "events.jsonl"] + [self.root / f"events.jsonl.{i}" for i in range(1, self.backups + 1)]
        for path in paths:
            if path.is_symlink() or path.exists() and not stat.S_ISREG(path.stat().st_mode):
                raise OSError("unsafe_tracking_file")
        return paths

    def append(self, batch):
        paths = self._paths()
        for row in batch:
            line = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
            if paths[0].exists() and paths[0].stat().st_size + len(line) > self.max_bytes:
                for i in range(self.backups, 0, -1):
                    if paths[i - 1].exists():
                        os.replace(paths[i - 1], paths[i])
            fd = os.open(paths[0], os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "ab") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(line)
                stream.flush()
                # Flush critical transitions and each bounded writer batch to stable storage.
                if row is batch[-1]:
                    os.fsync(stream.fileno())

    async def run(self):
        while not self.closed or self.pending:
            if not self.pending:
                self.wake.clear()
                await self.wake.wait()
                continue
            batch = [self.pending.popleft() for _ in range(min(128, len(self.pending)))]
            try:
                await asyncio.to_thread(self.append, batch)
            except Exception:
                self.write_failures += 1
                self.dropped += len(batch)
            if not self.closed:
                await asyncio.sleep(0.25)

    def status(self):
        return {"ha_session": self.session, "queued": len(self.pending), "dropped_events": self.dropped,
                "rejected_events": self.rejected, "write_failures": self.write_failures,
                "max_bytes": self.max_bytes * (self.backups + 1), "retention": "size_bounded",
                "recent_memory_since": self.recent[0]["utc"] if self.recent else None}

    def query(self, after, before, limit, room_id=None, cursor=None):
        """Read bounded files; explicit cursor and coverage, never infer uptime from absence."""
        paths = self._paths(create=False)
        rows = []
        invalid = 0
        oldest = None
        cursor_found = cursor is None
        for path in reversed(paths):
            if not path.exists():
                continue
            with path.open(encoding="utf8") as stream:
                for line in stream:
                    try:
                        row = json.loads(line)
                        if row.get("schema") != 1 or type(row.get("utc")) is not str:
                            raise ValueError
                        oldest = row["utc"] if oldest is None else min(oldest, row["utc"])
                        row_cursor = {"ha_session": row.get("ha_session"), "sequence": row.get("sequence")}
                        if not cursor_found:
                            cursor_found = row_cursor == cursor
                            continue
                        source_time = row.get("data", {}).get("source_time_utc")
                        in_window = after <= row["utc"] <= before or isinstance(source_time, str) and after <= source_time <= before
                        if in_window and (room_id is None or row.get("room_id") == room_id):
                            if len(rows) == limit:
                                return {"events": rows, "more": True,
                                        "next_cursor": {k: rows[-1][k] for k in ("ha_session", "sequence")},
                                        "oldest_retained_utc": oldest, "invalid_lines": invalid, "cursor_found": True}
                            rows.append(row)
                    except (ValueError, TypeError):
                        invalid += 1
        return {"events": rows, "more": False,
                "next_cursor": {k: rows[-1][k] for k in ("ha_session", "sequence")} if rows else cursor,
                "oldest_retained_utc": oldest, "invalid_lines": invalid, "cursor_found": cursor_found}

    async def close(self):
        self.closed = True
        self.wake.set()
        if self.writer is not None:
            await asyncio.shield(self.writer)


class Tracker:
    def __init__(self, manager):
        self.manager = manager
        self.journal = Journal(manager.hass.config.path("intercom_tracking", manager.entry.entry_id))
        self.rooms = {}
        self.config = {"speaker_device_ids": []}
        self.speaker_cursor = {}
        self.last_speaker = {}
        self.previous_boot = {}
        self.speaker_anchors = {}
        self.rates = {}
        self.call_starts = {}
        self.task = self.speaker_task = None
        self.stopping = False

    async def start(self):
        from homeassistant.helpers.storage import Store
        self.store = Store(self.manager.hass, 1, f"intercom_m3_poc.tracking.{self.manager.entry.entry_id}")
        self.cursor_store = Store(self.manager.hass, 1, f"intercom_m3_poc.tracking_cursors.{self.manager.entry.entry_id}")
        checkpoint = await self.cursor_store.async_load()
        if checkpoint and type(checkpoint) is dict:
            for key, value in checkpoint.items():
                try:
                    key = str(uuid.UUID(key))
                    if (type(value) is dict and type(value["sequence"]) is int and value["sequence"] >= 0
                            and str(uuid.UUID(value["boot_id"])) == value["boot_id"]):
                        self.speaker_cursor[key] = value
                        self.previous_boot[key] = value["boot_id"]
                        if (isinstance(value.get("anchor_utc"), str) and type(value.get("anchor_uptime_ms")) is int
                                and type(value.get("anchor_uncertainty_ms")) is int):
                            datetime.fromisoformat(value["anchor_utc"])
                            self.speaker_anchors[key] = {value["boot_id"]: {
                                "utc": value["anchor_utc"], "uptime_ms": value["anchor_uptime_ms"],
                                "uncertainty_ms": value["anchor_uncertainty_ms"]}}
                except (ValueError, KeyError, TypeError):
                    continue
        saved = await self.store.async_load()
        if saved is not None:
            if (type(saved) is not dict or set(saved) != {"speaker_device_ids"}
                    or type(saved["speaker_device_ids"]) is not list or len(saved["speaker_device_ids"]) > 8):
                raise ValueError("invalid_tracking_configuration")
            self.config = {"speaker_device_ids": [str(uuid.UUID(x)) for x in saved["speaker_device_ids"]]}
        self.journal.writer = self.manager.hass.async_create_background_task(self.journal.run(), "intercom journal")
        self.stop_unsub = self.manager.hass.bus.async_listen("homeassistant_stop",
            lambda event: self.emit("ha.stop_requested", code="HOME_ASSISTANT_STOP"))
        self.emit("ha.started", code="INTEGRATION_STARTED",
                  **(await self.manager.hass.async_add_executor_job(provenance)))
        self.task = self.manager.hass.async_create_background_task(self.run(), "intercom room tracking")
        self.speaker_task = self.manager.hass.async_create_background_task(self.speakers(), "intercom speaker tracking")

    def emit(self, kind, **data):
        self.journal.emit(kind, **data)

    def exception(self, kind, error, **data):
        self.emit(kind, **(data | fault(error)))

    def call_log(self, event, item):
        call_id = item["call_id"]
        details = {key: item.get(key) for key in ("call_id", "type", "started_at", "ended_at",
                   "duration_seconds", "outcome", "reason", "timing")}
        if event == "started":
            if len(self.call_starts) >= 32:
                self.call_starts.pop(next(iter(self.call_starts)))
            self.call_starts[call_id] = time.monotonic()
        elif event == "ended":
            start = self.call_starts.pop(call_id, None)
            if start is not None:
                details["wall_duration_seconds"] = details["duration_seconds"]
                details["duration_seconds"] = round(max(0, time.monotonic() - start), 3)
                details["duration_basis"] = "monotonic_session"
                item["duration_seconds"] = details["duration_seconds"]
        for name in ("started_at", "ended_at"):
            value = details[name]
            details[name + "_utc"] = datetime.fromtimestamp(value, timezone.utc).isoformat() if isinstance(value, (int, float)) else None
        for room_id in item.get("room_ids", []):
            self.emit("call." + event, room_id=room_id, **details)

    async def configure(self, device_ids):
        if type(device_ids) is not list or len(device_ids) > 8 or len(set(device_ids)) != len(device_ids):
            raise ValueError("invalid_tracking_devices")
        controller = self.manager.legacy.component.deployment
        known = set(controller.targets) if controller else set()
        ids = [str(uuid.UUID(value)) for value in device_ids]
        if len(set(ids)) != len(ids) or not set(ids) <= known:
            raise ValueError("unknown_tracking_device")
        config = {"speaker_device_ids": ids}
        await self.store.async_save(config)
        self.config = config
        self.emit("tracking.configured", device_count=len(ids))
        return self.status()

    def status(self):
        return {**self.journal.status(), "configuration": self.config.copy(), "rooms": self.rooms.copy(),
                "speaker_samples": self.last_speaker.copy(),
                "writer_running": bool(self.journal.writer and not self.journal.writer.done()),
                "sampler_running": bool(self.task and not self.task.done()),
                "speaker_poller_running": bool(self.speaker_task and not self.speaker_task.done()),
                "availability_interval_seconds": 5, "heartbeat_interval_seconds": 30,
                "speaker_interval_seconds": 30, "recent_events": list(self.journal.recent)}

    async def sample(self):
        for removed in set(self.rooms) - set(self.manager.runtimes):
            self.emit("room.removed", room_id=removed, code="ROOM_REMOVED")
            self.rooms.pop(removed, None)
            self.rates.pop(removed, None)
        for room_id, runtime in list(self.manager.runtimes.items()):
            try:
                async with asyncio.timeout(4):
                    available = await runtime.availability()
                status = runtime.room_status()
                related = next((call for call in self.manager.calls.values() if room_id in call["room_ids"]), None)
                busy = status["busy"] or related is not None
                state = ("muted" if status["muted"] else "busy") if busy else (
                    "online" if available is True else "offline" if available is False else "unknown")
                pool = self.manager.endpoint_pool
                entry = pool.entries.get(room_id) if pool else None
                connected = bool(entry and not entry[0].closed and not any(task.done() for task in entry[1]))
                clock = getattr(entry[0], "clock", None) if entry else None
                owner = runtime.session.owner
                levels = {key: meter.summary() for key, meter in getattr(entry[0], "audio_levels", {}).items()} if entry else {}
                active_call_id = (__import__("base64").urlsafe_b64encode(owner.call_id).decode().rstrip("=") if owner
                                  else related["call_id"] if related else None)
                if busy and levels:
                    self.emit("audio.progress", room_id=room_id, call_id=active_call_id, levels=levels)
                snapshot = {"state": state, "reachable": available, "runtime_state": related["state"] if related else runtime.state,
                    "code": related["reason"] if related else runtime.reason, "room_muted": status["muted"], "backend": runtime.backend,
                    "report_age_ms": runtime.report_age_ms(), "connection_present": connected,
                    "clock_fresh": bool(connected and clock and clock.fresh(runtime.session.clock())),
                    "endpoint_code": pool.last_errors.get(room_id, "NONE") if pool else "NO_POOL",
                    "native_health_bits": getattr(entry[0], "status_health", None) if entry else None,
                    "native_status": getattr(entry[0], "status", None) if entry else None,
                    "call_id": active_call_id,
                    "metrics": {k: v for k, v in runtime.last_metrics.items() if k in METRICS}}
                previous = self.rooms.get(room_id)
                changed = previous is None or any(previous.get(k) != snapshot[k] for k in
                    ("state", "reachable", "runtime_state", "code", "room_muted", "connection_present", "clock_fresh", "call_id", "endpoint_code"))
                now = time.monotonic()
                if changed or now - self.rates.get(room_id, 0) >= 30:
                    self.emit("room.transition" if changed else "room.heartbeat", room_id=room_id, **snapshot)
                    self.rates[room_id] = now
                stamp = datetime.now(timezone.utc).isoformat()
                self.rooms[room_id] = snapshot | {"observed_utc": stamp,
                    "last_transition_utc": stamp if changed else previous.get("last_transition_utc")}
                # HA Recorder entities now follow each managed room, independent of any open browser.
                runtime._notify_status()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.exception("room.sample_failed", error, room_id=room_id)
                self.rooms[room_id] = {"state": "unknown", "reachable": None,
                    "observed_utc": datetime.now(timezone.utc).isoformat()}
        self.manager.notify()

    async def run(self):
        previous = time.monotonic()
        previous_wall = time.time()
        resources_at = -100.0
        while not self.stopping:
            now = time.monotonic()
            wall = time.time()
            step_ms = int(((wall - previous_wall) - (now - previous)) * 1000)
            if abs(step_ms) >= 1000:
                self.emit("ha.clock_changed", wall_step_ms=step_ms)
            previous_wall = wall
            if now - previous > 15:
                self.emit("ha.sampling_gap", elapsed_ms=int((now - previous) * 1000))
            previous = now
            try:
                await self.sample()
                if now - resources_at >= 30:
                    system = await self.manager.hass.async_add_executor_job(host_resources, self.journal.root.parent)
                    self.emit("ha.resources", resources=system, logger=self.journal.status())
                    resources_at = now
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.exception("ha.sampler_failed", error)
            await asyncio.sleep(5)

    def source_time(self, device_id, event):
        anchor = self.speaker_anchors.get(device_id, {}).get(event.get("boot_id"))
        if not anchor:
            return {"source_time_utc": None, "timing": "unmapped_boot"}
        delta = event["uptime_ms"] - anchor["uptime_ms"]
        # Estimate only; 1000 ppm drift allowance plus observation window and scheduling reserve.
        stamp = datetime.fromisoformat(anchor["utc"]) + timedelta(milliseconds=delta)
        return {"source_time_utc": stamp.isoformat(), "timing": "estimated_from_boot_uptime",
                "source_time_uncertainty_ms": anchor["uncertainty_ms"] + int(abs(delta) * 0.001) + 1000}

    async def speakers(self):
        from .speaker_tracking import read_tracking
        while not self.stopping:
            for device_id in list(self.config["speaker_device_ids"]):
                controller = self.manager.legacy.component.deployment
                if controller is None or device_id not in controller.targets:
                    self.emit("speaker.poll_skipped", room_id=device_id, code="NO_ENROLLMENT")
                    continue
                if controller.has_reserved_host(controller.targets[device_id].host):
                    self.emit("speaker.poll_skipped", room_id=device_id, code="DEPLOYMENT_RESERVED")
                    continue
                try:
                    target, credentials = await self.manager.hass.async_add_executor_job(controller._enrollment, device_id)
                    observed = await read_tracking(target, credentials, self.speaker_cursor.get(device_id))
                    self.emit("speaker.observed", room_id=device_id, sample=observed["sample"],
                              elapsed_ms=observed["elapsed_ms"], collector=observed["collector"], catchup_pending=observed["more"])
                    self.last_speaker[device_id] = observed["sample"] | {"ha_received_utc": observed["received_utc"]}
                    boot = observed["sample"].get("boot_id")
                    anchors = self.speaker_anchors.setdefault(device_id, {})
                    anchors[boot] = {"utc": observed["received_utc"], "uptime_ms": observed["observed_uptime_ms"],
                                     "uncertainty_ms": observed["elapsed_ms"]}
                    if len(anchors) > 4:
                        anchors.pop(next(iter(anchors)))
                    old = self.previous_boot.get(device_id)
                    if old and boot != old:
                        self.emit("speaker.reboot", room_id=device_id, previous_boot_id=old,
                                  boot_id=boot, code="CAUSE_UNDETERMINED",
                                  **self.source_time(device_id, {"boot_id": boot, "uptime_ms": 0}))
                    self.previous_boot[device_id] = boot
                    if observed["gap"]:
                        self.emit("speaker.history_gap", room_id=device_id, code="SPEAKER_JOURNAL_RESET" if observed.get("reset") else "SPEAKER_LOG_ROTATED")
                    if observed.get("boot"):
                        self.emit("speaker.boot_record", room_id=device_id, evidence=observed["boot"])
                    for event in observed["events"]:
                        timing = self.source_time(device_id, event)
                        if event["event"] in ("wifi_disconnected", "wifi_reconnected"):
                            self.emit("speaker." + event["event"], room_id=device_id, layer="wifi",
                                      boot_id=event["boot_id"], uptime_ms=event["uptime_ms"],
                                      **event["data"], **timing)
                        else:
                            self.emit("speaker.event", room_id=device_id, evidence=event, **timing)
                    self.speaker_cursor[device_id] = observed["cursor"] | {
                        "anchor_utc": anchors[boot]["utc"], "anchor_uptime_ms": anchors[boot]["uptime_ms"],
                        "anchor_uncertainty_ms": anchors[boot]["uncertainty_ms"]}
                    await self.cursor_store.async_save(self.speaker_cursor)
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    self.exception("speaker.poll_failed", error, room_id=device_id,
                                   code=type(error).__name__)
            await asyncio.sleep(30)

    async def close(self):
        self.stopping = True
        if getattr(self, "stop_unsub", None):
            self.stop_unsub()
            self.stop_unsub = None
        for task in (self.task, self.speaker_task):
            if task is not None:
                task.cancel()
        await asyncio.gather(*(task for task in (self.task, self.speaker_task) if task), return_exceptions=True)
        self.emit("ha.stopped", code="INTEGRATION_UNLOADED")
        await self.journal.close()
