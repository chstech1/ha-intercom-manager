"""Reauthorize an explicitly commissioned lab sidecar on the exact 1.02.06 stock pair."""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid

from .speaker_deployment import LAB_APPLICATION_SHA256, PreflightError, _run_fixed
from .speaker_tracking import COLLECTOR_PINS

MARKER = "stock-lab-runtime.json"
STOCK_APP = "6c089791b16b26fc6d92d65b9723dca715f986629d645885fb957ea17fb3d28e"
STOCK_INIT = "903f3ba201a6e70f71a1e5ce3e605ea0ec510e18449989aeb88f02c0b113f4c2"
RUNNER_SHA256 = "cedae6828c33d243fed96dc9c6358b5bdb76f05c2a4c037b34dad34d27fadadd"
SERVICE_SHA256 = "2795f3b436f0e6fa1d7e9bdccba76850bf157be8445d1a14186d55585fbd206c"

INSPECT = r"""set -eu
root=/data/intercom-lab-runtime
lock=/tmp/intercom-stock-lab.lock
test "$(hostname)" = SERIAL
test "$(cat /sys/class/net/wlan0/address)" = MAC
test "$(uname -m)" = aarch64
test "$(jq -er '.device.modelID' /data/conf/device.json)" = 3RAB01090D
test -d "$root" && test ! -L "$root" && test "$(ls -ldn "$root" | awk '{print $1 ":" $3}')" = drwx------:0
test -f "$root/run.sh" && test ! -L "$root/run.sh"
test "$(sha256sum "$root/run.sh" | cut -c1-64)" = RUNNER
pid=$(pidof linux-voice-assistant-cpp 2>/dev/null || true)
case "$pid" in ''|*[!0-9]*) pid=0;; esac
exe=$(readlink "/proc/$pid/exe" 2>/dev/null || true)
if [ "$exe" = "$root/linux-voice-assistant-cpp" ]; then
    printf 'running\n'
    exit 0
fi
if [ "$exe" != /usr/bin/linux-voice-assistant-cpp ] ||
    ! wpa_cli -i wlan0 status | grep -qx 'wpa_state=COMPLETED'; then
    printf 'waiting\n'
    exit 0
fi
printf 'stock\n'
cat /proc/sys/kernel/random/boot_id
awk '{printf "%.0f\n",$1*1000000}' /proc/uptime
"""

# Only the fresh boot ticket is supplied on stdin. The protected commissioning
# files, firmware paths, and launcher are all fixed, and already on the device.
START = r"""set -eu
umask 077
root=/data/intercom-lab-runtime
clock=/tmp/intercom-m56-boot.clock.json
lock=/tmp/intercom-stock-lab.lock
test "$(hostname)" = SERIAL
test "$(cat /sys/class/net/wlan0/address)" = MAC
test "$(cat /proc/sys/kernel/random/boot_id)" = BOOT
test ! -e /data/intercom-m56-install/pending && test ! -e /data/intercom-m56-install/lock
test ! -e /tmp/intercom-lab.lock
test -f "$root/run.sh" && test ! -L "$root/run.sh"
test "$(sha256sum "$root/run.sh" | cut -c1-64)" = RUNNER
test "$(sha256sum /usr/bin/linux-voice-assistant-cpp | cut -c1-64)" = STOCK_APP
test "$(sha256sum /etc/init.d/S99ha-speaker | cut -c1-64)" = STOCK_INIT
test "$(sha256sum "$root/linux-voice-assistant-cpp" | cut -c1-64)" = LAB_APP
test "$(sha256sum "$root/intercom_m3_poc.json" | cut -c1-64)" = CONFIG
pid=$(cat /var/run/thirdreality/voice-assistant.pid)
test "$(readlink "/proc/$pid/exe")" = /usr/bin/linux-voice-assistant-cpp
if [ -d "$lock" ] && [ ! -L "$lock" ]; then
    if [ -f "$lock/owner" ] && [ ! -L "$lock/owner" ]; then
        read -r owner ticks < "$lock/owner"
        case "$owner:$ticks" in *[!0-9:]*|:*|*:) exit 1;; esac
        test "$(awk '{print $22}' "/proc/$owner/stat" 2>/dev/null || true)" != "$ticks"
        unlink "$lock/owner"
    fi
    rmdir "$lock"
fi
test ! -e "$clock" && test ! -L "$clock"
ticket=$(mktemp /tmp/intercom-stock-lab-clock.XXXXXX)
trap 'if [ -f "$ticket" ]; then unlink "$ticket"; fi' EXIT
cat > "$ticket"
test "$(sha256sum "$ticket" | cut -c1-64)" = TICKET
mv "$ticket" "$clock"
service=/etc/init.d/S97intercom-diagnostics
collector=/data/intercom-diagnostics/collector.sh
if [ -f "$service" ] && [ ! -L "$service" ] && [ -f "$collector" ] && [ ! -L "$collector" ] &&
    [ "$(sha256sum "$service" | cut -c1-64)" = SERVICE ]; then
    case "$(sha256sum "$collector" | cut -c1-64)" in
        COLLECTOR)
            "$service" start >/dev/null 2>&1 || true;;
    esac
fi
nohup setsid /bin/sh "$root/run.sh" SERIAL MAC CONFIG TICKET </dev/null >/tmp/intercom-stock-lab.launch.log 2>&1 &
printf 'started\n'
"""


def validate_marker(value):
    if (type(value) is not dict or set(value) != {
            "schema", "configuration_sha256", "clock_floor_utc_us", "clock_generation"}
            or type(value["schema"]) is not int or value["schema"] != 1
            or not isinstance(value["configuration_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["configuration_sha256"])
            or type(value["clock_floor_utc_us"]) is not int or value["clock_floor_utc_us"] <= 0
            or type(value["clock_generation"]) is not int or value["clock_generation"] <= 0):
        raise PreflightError("LAB_RUNTIME_MARKER_INVALID")
    return value


def _command(template, target, **fields):
    fields = dict(SERIAL=target.serial, MAC=target.mac, RUNNER=RUNNER_SHA256,
                  STOCK_APP=STOCK_APP, STOCK_INIT=STOCK_INIT, LAB_APP=LAB_APPLICATION_SHA256,
                  SERVICE=SERVICE_SHA256, COLLECTOR=COLLECTOR_PINS) | fields
    return re.sub(r"\b(" + "|".join(fields) + r")\b", lambda match: fields[match[0]], template)


async def inspect(target, credentials):
    low = time.time_ns() // 1000
    _, data = await _run_fixed(target, credentials, _command(INSPECT, target), duration=12)
    high = time.time_ns() // 1000
    lines = data.decode("ascii").splitlines()
    if lines in (["running"], ["waiting"]):
        return lines[0], None
    try:
        state, boot, uptime = lines
        anchor = int(uptime)
        if state != "stock" or str(uuid.UUID(boot)) != boot or not 0 < anchor < 2**63:
            raise ValueError
    except (ValueError, TypeError):
        raise PreflightError("LAB_RUNTIME_METADATA_INVALID") from None
    return state, (boot, anchor, low, high)


async def start(target, credentials, marker, observation):
    boot, anchor, low, high = observation
    floor = marker["clock_floor_utc_us"]
    if low - 10_000 < floor or not 0 < high - low <= 3_000_000:
        raise PreflightError("LAB_BOOT_CLOCK_UNAVAILABLE")
    config = marker["configuration_sha256"]
    ticket = {"schema": 1, "boot_id": boot, "nonce": uuid.uuid4().hex, "boottime_us": anchor,
              "ha_utc_low_us": low, "ha_utc_high_us": high, "generation": marker["clock_generation"],
              "floor_utc_us": floor, "max_rate_ppb": 1_000_000, "application_sha256": LAB_APPLICATION_SHA256,
              "configuration_sha256": config}
    payload = (json.dumps(ticket, sort_keys=True) + "\n").encode()
    _, data = await _run_fixed(target, credentials, _command(
        START, target, BOOT=boot, CONFIG=config, TICKET=hashlib.sha256(payload).hexdigest()), payload, duration=15)
    if data != b"started\n":
        raise PreflightError("LAB_RUNTIME_START_UNVERIFIED")
