"""Read-only diagnostics on explicitly selected, already enrolled pinned SSH targets."""
from __future__ import annotations
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time

from .speaker_deployment import _run_fixed, PreflightError
from .tracking import clean

# This file is public source, copied unchanged into the separate lab kit.
COLLECTOR_SHA256 = "5bf56718a216ecbd23a64fdcb60a257db7bec1228e35ae486666827d7331b639"
COLLECTOR_PINS = "|".join((COLLECTOR_SHA256,
    "c3670c6109ca4c98f4f4a3d4d731542627acc852f06d3011985a99944b724f53",
    "c5fa316374f09ebb4c2bd9dff9cdc50dd188b4353a83489fdcfcf4f3378e9d83"))
BOOT = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def parse_observation(data, cursor):
    if len(data) > 65536:
        raise PreflightError("TRACKING_OUTPUT_LIMIT")
    try:
        value = json.loads(data)
        if type(value) is not dict or value.get("schema") != 1 or value.get("collector") not in ("installed", "missing"):
            raise ValueError
        sample = value["sample"]
        if (type(sample) is not dict or not BOOT.fullmatch(sample.get("boot_id", ""))
                or type(sample.get("uptime_ms")) is not int or sample["uptime_ms"] < 0):
            raise ValueError
        observed_uptime = value["observed_uptime_ms"]
        if type(observed_uptime) is not int or observed_uptime < sample["uptime_ms"]:
            raise ValueError
        value["sample"]["sample_age_ms"] = observed_uptime - sample["uptime_ms"]
        if value["sample"]["sample_age_ms"] > 30000:
            value["sample"]["collector_stale"] = True
        events = value["events"]
        if type(events) is not list or len(events) > 24:
            raise ValueError
        if type(value.get("reset", False)) is not bool:
            raise ValueError
        last = 0 if value.get("reset") else (cursor or {}).get("sequence", 0)
        for event in events:
            if (type(event) is not dict or event.get("schema") != 1
                    or not BOOT.fullmatch(event.get("boot_id", ""))
                    or type(event.get("sequence")) is not int or event["sequence"] <= last
                    or type(event.get("uptime_ms")) is not int or event["uptime_ms"] < 0
                    or event.get("event") not in {"boot", "heartbeat", "transition", "collector_started",
                        "collector_stopped", "software_reboot_requested", "native_fault",
                        "wifi_disconnected", "wifi_reconnected"}):
                raise ValueError
            if event["event"] == "wifi_disconnected" and event.get("data") != {"code": "WPA_DISCONNECTED"}:
                raise ValueError
            if event["event"] == "wifi_reconnected":
                detail = event["data"]
                if (type(detail) is not dict or set(detail) != {"code", "outage_ms"}
                        or detail["code"] != "WPA_CONNECTED" or type(detail["outage_ms"]) is not int
                        or not 0 <= detail["outage_ms"] <= event["uptime_ms"]):
                    raise ValueError
            last = event["sequence"]
        if (type(value["cursor"]) is not dict or value["cursor"].get("sequence") != last
                or not BOOT.fullmatch(value["cursor"].get("boot_id", ""))
                or type(value.get("more")) is not bool or type(value.get("gap")) is not bool):
            raise ValueError
        clean(value)
        return value
    except (ValueError, TypeError, KeyError, OverflowError):
        raise PreflightError("INVALID_TRACKING_METADATA") from None


async def read_tracking(target, credentials, cursor=None):
    cursor = cursor or {"boot_id": "none", "sequence": 0}
    if (cursor["boot_id"] != "none" and not BOOT.fullmatch(cursor["boot_id"])) or type(cursor["sequence"]) is not int or cursor["sequence"] < 0:
        raise PreflightError("INVALID_TRACKING_CURSOR")
    command = r'''set -eu
collector=/data/intercom-diagnostics/collector.sh
up=$(awk '{printf "%.0f",$1*1000}' /proc/uptime)
boot=$(cat /proc/sys/kernel/random/boot_id)
if [ -e "$collector" ] || [ -L "$collector" ]; then
 [ -f "$collector" ] && [ ! -L "$collector" ]
 [ "$(ls -ln "$collector" | awk '{print $2 ":" $3 ":" $1}')" = '1:0:-rwx------' ]
 case "$(sha256sum "$collector" | cut -c1-64)" in PIN) :;; *) exit 1;; esac
 result=$(/bin/sh "$collector" export BOOT SEQ)
 up=$(awk '{printf "%.0f",$1*1000}' /proc/uptime)
 printf '%s\n' "$result" | jq -c --argjson up "$up" '. + {collector:"installed",observed_uptime_ms:$up}'
else
 pid=$(pidof linux-voice-assistant-cpp 2>/dev/null | awk '{print $1}')
 jq -cn --arg boot "$boot" --argjson up "$up" --argjson pid "${pid:-0}" \
  '{schema:1,collector:"missing",observed_uptime_ms:$up,sample:{boot_id:$boot,uptime_ms:$up,voice:{pid:$pid}},events:[],more:false,gap:false,cursor:{boot_id:$boot,sequence:SEQ}}'
fi
'''.replace("PIN", COLLECTOR_PINS).replace("BOOT", cursor["boot_id"]).replace("SEQ", str(cursor["sequence"]))
    started = time.monotonic()
    _, output = await _run_fixed(target, credentials, command, duration=12, output_limit=65536)
    result = parse_observation(output, cursor)
    result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    result["received_utc"] = datetime.now(timezone.utc).isoformat()
    return result
