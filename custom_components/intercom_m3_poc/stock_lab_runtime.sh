#!/bin/sh
# Run the lab endpoint over the reviewed stock voice service. The vendor files
# stay in place so a boot or a stopped lab process can return to stock voice.
set -eu
umask 077
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
root=/data/intercom-lab-runtime
stock=/etc/init.d/S99ha-speaker
clock=/tmp/intercom-m56-boot.clock.json
lock=/tmp/intercom-stock-lab.lock
app=$root/linux-voice-assistant-cpp
child=''
child_start=''
stock_stopped=0
sha() { sha256sum "$1" | cut -c1-64; }

same_child() {
    [ -n "$child" ] && [ -n "$child_start" ] &&
      [ "$(awk '{print $22}' "/proc/$child/stat" 2>/dev/null)" = "$child_start" ] &&
      [ "$(readlink "/proc/$child/exe" 2>/dev/null)" = "$app" ]
}

restore_stock() {
    status=$?
    trap - EXIT INT TERM HUP
    if same_child; then
        kill -TERM "$child" 2>/dev/null || true
        sleep 2
        if same_child; then kill -KILL "$child" 2>/dev/null || true; fi
    fi
    if [ "$stock_stopped" = 1 ]; then "$stock" voice-assistant start || true; fi
    if [ -f "$clock" ] && [ "$(sha "$clock")" = "$ticket_hash" ]; then unlink "$clock"; fi
    unlink "$lock/owner" 2>/dev/null || true
    rmdir "$lock" 2>/dev/null || true
    exit "$status"
}

[ "$#" = 4 ] && [ "$(hostname)" = "$1" ] && [ "$(cat /sys/class/net/wlan0/address)" = "$2" ]
[ "$(sha /usr/bin/linux-voice-assistant-cpp)" = 6c089791b16b26fc6d92d65b9723dca715f986629d645885fb957ea17fb3d28e ]
[ "$(sha "$stock")" = 903f3ba201a6e70f71a1e5ce3e605ea0ec510e18449989aeb88f02c0b113f4c2 ]
[ "$(sha "$app")" = 46009f0cb4f697087d4bab66e0c7039e68f69a784c5717a105c21e92a77f35cd ]
[ "$(sha "$root/intercom_m3_poc.json")" = "$3" ]
[ "$(sha "$root/attention.wav")" = 47320cbb9e7013967a4efdf3925fb5c1f28b5ccfeb69bf6a6f7d71b8cf922286 ]
[ -f "$clock" ] && [ ! -L "$clock" ] && [ "$(sha "$clock")" = "$4" ]
ticket_hash=$4
[ ! -e /data/intercom-m56-install/pending ] && [ ! -e /data/intercom-m56-install/lock ]
[ "$(wpa_cli -i wlan0 status | grep '^wpa_state=')" = wpa_state=COMPLETED ]
stock_pid=$(cat /var/run/thirdreality/voice-assistant.pid)
[ "$(readlink "/proc/$stock_pid/exe")" = /usr/bin/linux-voice-assistant-cpp ]
name=$(jq -er '.device.name | select(type=="string" and length>0)' /data/conf/device.json)

mkdir "$lock"
trap restore_stock EXIT
trap 'exit 143' INT TERM HUP
printf '%s %s\n' "$$" "$(awk '{print $22}' "/proc/$$/stat")" > "$lock/owner"
stock_stopped=1
"$stock" voice-assistant stop
[ -f /tmp/ha_disable_voice ] && [ -z "$(pidof linux-voice-assistant-cpp 2>/dev/null || true)" ]
export MALLOC_MMAP_THRESHOLD_=131072 INTERCOM_POC_CONFIG=$root/intercom_m3_poc.json
"$app" --name "$name" --host 0.0.0.0 --port 6053 --wakeword-models "" --preferences-file "$root/sound.json" &
child=$!
child_start=$(awk '{print $22}' "/proc/$child/stat")
wait "$child"
