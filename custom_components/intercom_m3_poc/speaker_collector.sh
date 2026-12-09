#!/bin/sh
# Lab diagnostics sidecar. Metadata only; never opens an audio capture stream.
set -u
umask 077
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
ROOT=${INTERCOM_DIAGNOSTICS_ROOT:-}
if [ -n "$ROOT" ]; then
    case "$ROOT" in /tmp/intercom-tracking-fixture.*|/private/tmp/intercom-tracking-fixture.*) :;; *) exit 78;; esac
    [ -d "$ROOT" ] && [ ! -L "$ROOT" ] && [ "$(cat "$ROOT/.fixture" 2>/dev/null)" = tracking-fixture-v1 ] || exit 78
else
    [ "$(id -u)" = 0 ] || exit 1
fi
STATE=$ROOT/data/intercom-diagnostics
VOLATILE=$ROOT/tmp/intercom-diagnostics
PROC=$ROOT/proc
SYS=$ROOT/sys
MAX_BYTES=2097152
BACKUPS=7
mkdir -p "$STATE" "$VOLATILE"
for dir in "$STATE" "$VOLATILE"; do
    [ -d "$dir" ] && [ ! -L "$dir" ] || exit 1
    [ "$(ls -ldn "$dir" | awk '{print $3}')" = "$(id -u)" ] || exit 1
    chmod 700 "$dir"
done
regular() { [ -f "$1" ] && [ ! -L "$1" ] && [ "$(ls -ln "$1" | awk '{print $2 ":" $3}')" = "1:$(id -u)" ]; }
boot=$(cat "$PROC/sys/kernel/random/boot_id")
case "$boot" in ''|*[!0-9a-f-]*) exit 1;; esac
[ "${#boot}" = 36 ] || exit 1
uptime_ms() { awk '{printf "%.0f", $1*1000}' "$PROC/uptime"; }
number() { if [ -r "$1" ] && [ ! -L "$1" ]; then awk 'NR==1 && $1~/^[0-9]+$/ {print $1;ok=1;exit} END{if(!ok)print "null"}' "$1"; else echo null; fi; }
record_fault() {
    case "$1" in SAMPLE_FAILED|JOURNAL_WRITE_FAILED|SEQUENCE_WRITE_FAILED|ROTATION_FAILED|LATEST_WRITE_FAILED|BOOT_WRITE_FAILED) :;; *) return 1;; esac
    count=$(number "$VOLATILE/fault_count"); [ "$count" != null ] || count=0
    printf '%s\n' "$((count+1))" > "$VOLATILE/fault_count.new.$$" && mv -f "$VOLATILE/fault_count.new.$$" "$VOLATILE/fault_count"
    printf '%s\n' "$1" > "$VOLATILE/last_fault.new.$$" && mv -f "$VOLATILE/last_fault.new.$$" "$VOLATILE/last_fault"
}
last_fault() {
    code=$(cat "$VOLATILE/last_fault" 2>/dev/null || true)
    case "$code" in SAMPLE_FAILED|JOURNAL_WRITE_FAILED|SEQUENCE_WRITE_FAILED|ROTATION_FAILED|LATEST_WRITE_FAILED|BOOT_WRITE_FAILED) printf '%s' "$code";; *) printf 'NONE';; esac
}
alsa_pointer() { [ -r "$1" ] || { echo null; return; }; awk -v key="$2:" '$1==key && $2~/^[0-9]+$/ {print $2;ok=1;exit} END{if(!ok)print "null"}' "$1" 2>/dev/null; }

process() {
    if [ -n "$ROOT" ]; then p=$(cat "$ROOT/pids/$1" 2>/dev/null || true); else p=$(pidof "$1" 2>/dev/null | awk '{print $1}'); fi
    case "$p" in ''|*[!0-9]*) printf '{"pid":0,"start_ticks":0}'; return;; esac
    [ -r "$PROC/$p/stat" ] || { printf '{"pid":0,"start_ticks":0}'; return; }
    ticks=$(awk '{print $22}' "$PROC/$p/stat")
    cpu=$(awk '{printf "%.0f",$14+$15}' "$PROC/$p/stat")
    rss=$(awk '/^VmRSS:/ {print $2;ok=1}END{if(!ok)print "null"}' "$PROC/$p/status" 2>/dev/null)
    threads=$(awk '/^Threads:/ {print $2;ok=1}END{if(!ok)print "null"}' "$PROC/$p/status" 2>/dev/null)
    fds=null; [ ! -d "$PROC/$p/fd" ] || fds=$(ls -1 "$PROC/$p/fd" 2>/dev/null | wc -l | tr -d ' ')
    jq -cn --argjson pid "$p" --argjson start "${ticks:-0}" --argjson cpu "$cpu" \
       --argjson rss "${rss:-null}" --argjson threads "${threads:-null}" --argjson fds "${fds:-null}" \
       '{pid:$pid,start_ticks:$start,cpu_ticks:$cpu,rss_kb:$rss,threads:$threads,fd_count:$fds}'
}
bounded_pactl() {
    # Small control query only; never inspect media, stream properties or user names.
    pactl "$@" > "$VOLATILE/pulse.tmp" 2>/dev/null & child=$!
    (sleep 2; kill "$child" 2>/dev/null || true) & guard=$!
    wait "$child" 2>/dev/null; result=$?
    kill "$guard" 2>/dev/null || true
    wait "$guard" 2>/dev/null || true
    if [ "$result" = 0 ]; then cat "$VOLATILE/pulse.tmp"; fi
    rm -f "$VOLATILE/pulse.tmp"
    return "$result"
}
sample() {
    voice=$(process linux-voice-assistant-cpp)
    pulse=$(process pulseaudio)
    netmonitor=$(process netmonitor)
    free_disk=null
    if [ -z "$ROOT" ]; then free_disk=$(df -Pk "$STATE" | awk 'END{print $4}'); fi
    cap_hw=$(alsa_pointer "$PROC/asound/card0/pcm2c/sub0/status" hw_ptr)
    cap_app=$(alsa_pointer "$PROC/asound/card0/pcm2c/sub0/status" appl_ptr)
    out_hw=$(alsa_pointer "$PROC/asound/card0/pcm1p/sub0/status" hw_ptr)
    out_app=$(alsa_pointer "$PROC/asound/card0/pcm1p/sub0/status" appl_ptr)
    carrier=$(number "$SYS/class/net/wlan0/carrier")
    rx=$(number "$SYS/class/net/wlan0/statistics/rx_bytes")
    tx=$(number "$SYS/class/net/wlan0/statistics/tx_bytes")
    rx_errors=$(number "$SYS/class/net/wlan0/statistics/rx_errors")
    tx_errors=$(number "$SYS/class/net/wlan0/statistics/tx_errors")
    rx_drops=$(number "$SYS/class/net/wlan0/statistics/rx_dropped")
    tx_drops=$(number "$SYS/class/net/wlan0/statistics/tx_dropped")
    signal=$(awk '/wlan0:/ {gsub(/\./,"",$4);if($4~/^-?[0-9]+$/)print $4}' "$PROC/net/wireless" 2>/dev/null)
    case "$signal" in ''|*[!0-9-]*) signal=null;; esac
    route=false; awk 'NR>1 && $1=="wlan0" && $2=="00000000" {found=1} END {exit found?0:1}' "$PROC/net/route" 2>/dev/null && route=true
    ip=false; address=unknown; gateway=unknown
    if [ -z "$ROOT" ]; then
        address=$(ip -4 addr show dev wlan0 2>/dev/null | awk '/inet /{split($2,a,"/");print a[1];exit}')
        gateway=$(ip -4 route show default 2>/dev/null | awk '/default via/{print $3;exit}')
        case "$address" in ''|*[!0-9.]*) address=unknown;; *) ip=true;; esac
        case "$gateway" in ''|*[!0-9.]*) gateway=unknown;; esac
    fi
    listener=$(awk 'NR>1 && $2~/:[1][7][A][6]$/ && $4=="0A" {n++} END {print n+0}' "$PROC/net/tcp" 2>/dev/null)
    # 6054 decimal = 17A6 hex; count existing native sessions without connecting.
    native_connections=$(awk 'NR>1 && $2~/:17A6$/ && $4=="01" {n++} END {print n+0}' "$PROC/net/tcp" 2>/dev/null)
    free_kb=$(awk '/MemAvailable:/ {print $2;found=1} END{if(!found)print "null"}' "$PROC/meminfo")
    load=$(awk '{print $1}' "$PROC/loadavg")
    locks=false; [ ! -e "$ROOT/data/intercom-m56-install/lock" ] || locks=true
    pending=false; [ ! -e "$ROOT/data/intercom-m56-install/pending" ] || pending=true
    clock=false; [ ! -f "$ROOT/tmp/intercom-m56-boot.clock.json" ] || clock=true
    sink_mute=null; source_mute=null; sink_percent=null; source_percent=null
    sink_state=unknown; source_state=unknown; pulse_query=false
    default_source=unknown; default_sink=unknown; default_source_monitor=false
    if [ -z "$ROOT" ] && command -v pactl >/dev/null 2>&1; then
        default_source=$(bounded_pactl get-default-source || true)
        default_sink=$(bounded_pactl get-default-sink || true)
        case "$default_source" in ''|*[!A-Za-z0-9_.:-]*) default_source=unknown;; esac
        case "$default_sink" in ''|*[!A-Za-z0-9_.:-]*) default_sink=unknown;; esac
        case "$default_source" in *.monitor) default_source_monitor=true;; esac
        sinks=$(bounded_pactl list short sinks) && pulse_query=true
        sources=$(bounded_pactl list short sources) || pulse_query=false
        sink_state=$(printf '%s\n' "$sinks" | awk '$2!~/monitor/ && $3=="module-alsa-sink.c"{print $NF;exit}')
        source_state=$(printf '%s\n' "$sources" | awk '$2!~/monitor/ && $3=="module-alsa-source.c"{print $NF;exit}')
        case "$sink_state" in RUNNING|IDLE|SUSPENDED) :;; *) sink_state=unknown;; esac
        case "$source_state" in RUNNING|IDLE|SUSPENDED) :;; *) source_state=unknown;; esac
        muted=$(bounded_pactl get-sink-mute @DEFAULT_SINK@ || true)
        case "$muted" in 'Mute: yes') sink_mute=true;; 'Mute: no') sink_mute=false;; esac
        muted=$(bounded_pactl get-source-mute @DEFAULT_SOURCE@ || true)
        case "$muted" in 'Mute: yes') source_mute=true;; 'Mute: no') source_mute=false;; esac
        sink_percent=$(bounded_pactl get-sink-volume @DEFAULT_SINK@ | awk '{for(i=1;i<=NF;i++)if($i~/^[0-9]+%$/){gsub(/%/,"",$i);print $i;exit}}')
        source_percent=$(bounded_pactl get-source-volume @DEFAULT_SOURCE@ | awk '{for(i=1;i<=NF;i++)if($i~/^[0-9]+%$/){gsub(/%/,"",$i);print $i;exit}}')
        case "$sink_percent" in ''|*[!0-9]*) sink_percent=null;; esac
        case "$source_percent" in ''|*[!0-9]*) source_percent=null;; esac
    fi
    capture_state=$(awk '/^state:/ {print $2;exit}' "$PROC/asound/card0/pcm2c/sub0/status" 2>/dev/null)
    playback_state=$(awk '/^state:/ {print $2;exit}' "$PROC/asound/card0/pcm1p/sub0/status" 2>/dev/null)
    case "$capture_state" in RUNNING|PREPARED|XRUN|SUSPENDED|DRAINING|SETUP|OPEN) :;; *) capture_state=unknown;; esac
    case "$playback_state" in RUNNING|PREPARED|XRUN|SUSPENDED|DRAINING|SETUP|OPEN) :;; *) playback_state=unknown;; esac
    app_faults=0
    if regular "$ROOT/data/intercom-m56-install/application.log"; then
        app_faults=$(grep -cE ' ERROR | FATAL |Segmentation fault|terminate called|Assertion.*failed' "$ROOT/data/intercom-m56-install/application.log" || true)
    fi
    kernel_oom=0; kernel_faults=0; audio_reboots=0; voice_restarts=0
    if [ -z "$ROOT" ]; then
        kernel_oom=$(dmesg 2>/dev/null | grep -ciE 'out of memory|oom-kill|killed process' || true)
        kernel_faults=$(dmesg 2>/dev/null | grep -ciE 'segfault|kernel panic|watchdog.*lockup|I/O error' || true)
    fi
    if regular "$ROOT/data/intercom-m56-install/monitor.log"; then
        audio_reboots=$(grep -c 'pulseaudio died, rebooting' "$ROOT/data/intercom-m56-install/monitor.log" || true)
        voice_restarts=$(grep -c 'voice-assistant not running, restarting' "$ROOT/data/intercom-m56-install/monitor.log" || true)
    fi
    jq -cn --argjson disk "$free_disk" --argjson cap_hw "$cap_hw" --argjson cap_app "$cap_app" \
        --argjson out_hw "$out_hw" --argjson out_app "$out_app" --argjson io_faults "$(number "$VOLATILE/fault_count")" \
        --arg io_code "$(last_fault)" --arg address "$address" --arg gateway "$gateway" --arg dsink "$default_sink" --arg dsource "$default_source" --argjson monitor "$default_source_monitor" --argjson oom "$kernel_oom" --argjson faults_kernel "$kernel_faults" --argjson audio_reboots "$audio_reboots" --argjson voice_restarts "$voice_restarts" --arg boot "$boot" --argjson up "$(uptime_ms)" --argjson voice "$voice" --argjson pulse "$pulse" --argjson netmonitor "$netmonitor" \
        --argjson carrier "$carrier" --argjson signal "$signal" --argjson rx "$rx" --argjson tx "$tx" \
        --argjson rxerr "$rx_errors" --argjson txerr "$tx_errors" --argjson rxdrop "$rx_drops" --argjson txdrop "$tx_drops" \
        --argjson route "$route" --argjson ip "$ip" --argjson listener "${listener:-0}" --argjson connections "${native_connections:-0}" \
        --argjson mem "$free_kb" --argjson load "$load" --argjson lock "$locks" --argjson pending "$pending" --argjson clock "$clock" \
        --arg sink "$sink_state" --arg source "$source_state" --arg capture "$capture_state" --arg playback "$playback_state" \
        --argjson smute "$sink_mute" --argjson cmute "$source_mute" --argjson svolume "${sink_percent:-null}" --argjson cvolume "${source_percent:-null}" \
        --argjson pulse_query "$pulse_query" --argjson faults "$app_faults" \
        '{disk_free_kb:$disk,alsa_capture_hw_ptr:$cap_hw,alsa_capture_app_ptr:$cap_app,alsa_playback_hw_ptr:$out_hw,alsa_playback_app_ptr:$out_app,collector_fault_count:$io_faults,collector_fault_code:$io_code,ipv4_address:$address,default_gateway:$gateway,default_sink:$dsink,default_source:$dsource,default_source_is_monitor:$monitor,
          kernel_oom_lines:$oom,kernel_fault_lines:$faults_kernel,monitor_audio_reboots:$audio_reboots,monitor_voice_restarts:$voice_restarts,
          boot_id:$boot,uptime_ms:$up,voice:$voice,pulse:$pulse,netmonitor:$netmonitor,wifi_carrier:$carrier,wifi_signal_dbm:$signal,
          rx_bytes:$rx,tx_bytes:$tx,rx_errors:$rxerr,tx_errors:$txerr,rx_drops:$rxdrop,tx_drops:$txdrop,
          default_route:$route,ipv4_present:$ip,native_listener:$listener,native_connections:$connections,
          memory_available_kb:$mem,load_1m:$load,install_lock:$lock,transaction_pending:$pending,boot_clock_present:$clock,
          sink_state:$sink,source_state:$source,alsa_capture_state:$capture,alsa_playback_state:$playback,
          sink_muted:$smute,source_muted:$cmute,sink_percent:$svolume,source_percent:$cvolume,pulse_query:$pulse_query,native_fault_lines:$faults}'
}
lock_writer() {
    tries=0
    while ! mkdir "$VOLATILE/write.lock" 2>/dev/null; do
        if regular "$VOLATILE/write.lock/owner"; then
            read -r pid ticks < "$VOLATILE/write.lock/owner"
            case "$pid:$ticks" in ''|*[!0-9:]*|:*|*:) return 1;; esac
            if [ ! -r "/proc/$pid/stat" ] || [ "$(awk '{print $22}' "/proc/$pid/stat")" != "$ticks" ]; then
                rm -f "$VOLATILE/write.lock/owner"; rmdir "$VOLATILE/write.lock" 2>/dev/null || true
            fi
        fi
        tries=$((tries+1)); [ "$tries" -lt 20 ] || return 1
        sleep 0.1
    done
    printf '%s %s\n' "$$" "$(awk '{print $22}' /proc/$$/stat)" > "$VOLATILE/write.lock/owner"
}
unlock_writer() { rm -f "$VOLATILE/write.lock/owner"; rmdir "$VOLATILE/write.lock"; }
current_sequence() {
    maximum=0
    if regular "$STATE/sequence"; then
        stored=$(cat "$STATE/sequence")
        case "$stored" in ''|*[!0-9]*) :;; *) maximum=$stored;; esac
    fi
    for file in "$STATE/events.jsonl.1" "$STATE/events.jsonl"; do
        if regular "$file"; then
            observed=$(tail -n 4 "$file" | jq -Rr 'fromjson? | .sequence | select(type=="number")' | awk 'BEGIN{n=0}$1>n{n=$1}END{printf "%.0f",n}')
            [ "$observed" -le "$maximum" ] || maximum=$observed
        fi
    done
    printf '%s\n' "$maximum"
}

event() {
    kind=$1; detail=$2
    case "$kind" in boot|heartbeat|transition|collector_started|collector_stopped|software_reboot_requested|native_fault|wifi_disconnected|wifi_reconnected) :;; *) return 1;; esac
    lock_writer || return 1
    seq=$(current_sequence) || { unlock_writer; return 1; }
    case "$seq" in ''|*[!0-9]*) unlock_writer; return 1;; esac
    seq=$((seq+1)); [ ! -L "$STATE/sequence.new" ] || { unlock_writer; return 1; }
    if ! printf '%s\n' "$seq" > "$STATE/sequence.new" || ! mv -f "$STATE/sequence.new" "$STATE/sequence"; then
        record_fault SEQUENCE_WRITE_FAILED || true; unlock_writer; return 1
    fi
    dest=$STATE/events.jsonl
    for f in "$dest" "$dest".[1-7]; do [ ! -e "$f" ] && [ ! -L "$f" ] || regular "$f" || { unlock_writer; return 1; }; done
    if [ -f "$dest" ] && [ "$(wc -c < "$dest")" -ge "$MAX_BYTES" ]; then
        n=$BACKUPS
        while [ "$n" -gt 1 ]; do prev=$((n-1)); if [ -f "$dest.$prev" ] && ! mv -f "$dest.$prev" "$dest.$n"; then record_fault ROTATION_FAILED || true; unlock_writer; return 1; fi; n=$prev; done
        mv -f "$dest" "$dest.1" || { record_fault ROTATION_FAILED || true; unlock_writer; return 1; }
    fi
    # Device UTC is evidence only. HA adds a trustworthy receive time and boot/uptime mapping.
    row=$(jq -cn --arg utc "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" --arg boot "$boot" --arg event "$kind" \
        --argjson seq "$seq" --argjson up "${3:-$(uptime_ms)}" --argjson data "$detail" \
        '{schema:1,source:"speaker",device_utc:$utc,device_utc_trusted:false,boot_id:$boot,sequence:$seq,uptime_ms:$up,event:$event,data:$data}') || { unlock_writer; return 1; }
    [ "${#row}" -lt 4096 ] || { unlock_writer; return 1; }
    # A power cut can leave a partial line. Keep the evidence and start the next row on a new line.
    if { if [ -s "$dest" ] && [ -n "$(tail -c 1 "$dest")" ]; then printf '\n'; fi; } >> "$dest" &&
       printf '%s\n' "$row" >> "$dest"; then :
    else record_fault JOURNAL_WRITE_FAILED || true; unlock_writer; return 1; fi
    if [ "$kind" = boot ]; then
        if ! printf '%s\n' "$row" > "$STATE/boot.json.new" || ! mv -f "$STATE/boot.json.new" "$STATE/boot.json"; then
            record_fault BOOT_WRITE_FAILED || true; unlock_writer; return 1
        fi
    fi
    unlock_writer
}

wifi_change() {
    # wpa_cli calls the action serially, with the interface and association event.
    now=$(uptime_ms)
    since=$(number "$VOLATILE/wifi_since")
    case "$1" in
        DISCONNECTED)
            [ "$since" = null ] || return 0
            printf '%s\n' "$now" > "$VOLATILE/wifi_since.new.$$" &&
                mv -f "$VOLATILE/wifi_since.new.$$" "$VOLATILE/wifi_since" || return 1
            event wifi_disconnected '{"code":"WPA_DISCONNECTED"}' "$now"
            ;;
        CONNECTED)
            [ "$since" != null ] && [ "$now" -ge "$since" ] || return 0
            event wifi_reconnected "$(printf '{"code":"WPA_CONNECTED","outage_ms":%s}' "$((now-since))")" "$now" &&
                rm -f "$VOLATILE/wifi_since"
            ;;
    esac
}

export_records() {
    since_boot=${1:-none}; since_seq=${2:-0}
    case "$since_boot" in none) :;; *[!0-9a-f-]*|'') exit 1;; esac
    case "$since_seq" in ''|*[!0-9]*) exit 1;; esac
    if ! regular "$VOLATILE/latest.json"; then
        jq -cn --arg boot "$boot" --argjson up "$(uptime_ms)" --argjson seq "$since_seq" \
           --argjson faults "$(number "$VOLATILE/fault_count")" --arg code "$(last_fault)" \
           '{schema:1,sample:{boot_id:$boot,uptime_ms:$up,sample_missing:true,collector_fault_count:$faults,collector_fault_code:$code},
             boot:null,events:[],more:false,gap:false,cursor:{boot_id:$boot,sequence:$seq}}'
        return
    fi
    # Bounded ordered catch-up pages, including events from older retained boots.
    lock_writer || exit 1
    files=''
    for n in 7 6 5 4 3 2 1; do regular "$STATE/events.jsonl.$n" && files="$files $STATE/events.jsonl.$n"; done
    regular "$STATE/events.jsonl" && files="$files $STATE/events.jsonl"
    # Stream parsing bounds RAM and tolerates incomplete power-loss tail records.
    [ ! -L "$VOLATILE/export.page" ] || { unlock_writer; exit 1; }
    current_seq=$(current_sequence) || { unlock_writer; exit 1; }
    case "$current_seq" in ''|*[!0-9]*) unlock_writer; exit 1;; esac
    reset=false
    if [ "$since_seq" -gt "$current_seq" ]; then since_seq=0; reset=true; fi
    # Fixed paths have no spaces. At most 13 records are retained in the scratch page.
    jq -Rrc --argjson seq "$since_seq" 'fromjson? | select(.schema==1 and .sequence>$seq)' $files | head -n 13 > "$VOLATILE/export.page"
    jq -cs --argjson seq "$since_seq" --argjson reset "$reset" --slurpfile latest "$VOLATILE/latest.json" \
       --slurpfile boot_record "$STATE/boot.json" '
       . as $page | {schema:1,sample:$latest[0],boot:$boot_record[0],events:$page[:12],more:($page|length>12),
        reset:$reset,gap:($reset or (($page[0].sequence // ($seq+1))>($seq+1))),
        cursor:{boot_id:$latest[0].boot_id,sequence:($page[:12][-1].sequence // $seq)}}' "$VOLATILE/export.page"
    result=$?; rm -f "$VOLATILE/export.page"; unlock_writer; return "$result"
}
run() {
    old=null
    if regular "$STATE/boot.json"; then old=$(jq -r '.boot_id // "null"' "$STATE/boot.json"); fi
    if [ "$old" != "$boot" ]; then
        app_sha=unknown; init_sha=unknown
        if regular "$ROOT/usr/bin/linux-voice-assistant-cpp"; then app_sha=$(sha256sum "$ROOT/usr/bin/linux-voice-assistant-cpp" | cut -c1-64); fi
        if regular "$ROOT/etc/init.d/S99ha-speaker"; then init_sha=$(sha256sum "$ROOT/etc/init.d/S99ha-speaker" | cut -c1-64); fi
        event boot "$(jq -cn --arg previous "$old" --arg app "$app_sha" --arg init "$init_sha" '{previous_boot_id:$previous,cause:"unknown",application_sha256:$app,init_sha256:$init}')" || exit 1
    fi
    event collector_started '{}' || exit 1
    wifi_pid=''
    trap '
        if [ -n "$wifi_pid" ]; then kill "$wifi_pid" 2>/dev/null || true; wait "$wifi_pid" 2>/dev/null || true; fi
        event collector_stopped "{}" || true
        exit 0
    ' INT TERM HUP
    previous=''; ticks=0
    while :; do
        if [ -z "$ROOT" ] && command -v wpa_cli >/dev/null 2>&1 &&
           { [ -z "$wifi_pid" ] || ! kill -0 "$wifi_pid" 2>/dev/null; }; then
            wpa_cli -i wlan0 -r -a "$0" </dev/null >/dev/null 2>&1 &
            wifi_pid=$!
        fi
        current=$(sample) || { record_fault SAMPLE_FAILED || true; sleep 5; continue; }
        [ ! -L "$VOLATILE/latest.json" ] && [ ! -L "$VOLATILE/latest.json.new" ] || exit 1
        if ! printf '%s\n' "$current" > "$VOLATILE/latest.json.new" || ! mv -f "$VOLATILE/latest.json.new" "$VOLATILE/latest.json"; then
            record_fault LATEST_WRITE_FAILED || true; sleep 5; continue
        fi
        signature=$(printf '%s\n' "$current" | jq -c 'del(.uptime_ms,.rx_bytes,.tx_bytes,.memory_available_kb,.load_1m,.wifi_signal_dbm,.disk_free_kb,.alsa_capture_hw_ptr,.alsa_capture_app_ptr,.alsa_playback_hw_ptr,.alsa_playback_app_ptr,.voice.cpu_ticks,.voice.rss_kb,.voice.threads,.voice.fd_count,.pulse.cpu_ticks,.pulse.rss_kb,.pulse.threads,.pulse.fd_count,.netmonitor.cpu_ticks,.netmonitor.rss_kb,.netmonitor.threads,.netmonitor.fd_count)')
        if [ "$signature" != "$previous" ]; then event transition "$current" || true
        elif [ "$ticks" -ge 12 ]; then event heartbeat "$current" || true; ticks=0; fi
        previous=$signature; ticks=$((ticks+1))
        sleep 5
    done
}
case "${1:-}" in
    sample) sample;;
    run) run;;
    wlan0) wifi_change "${2:-}";;
    export) export_records "${2:-none}" "${3:-0}";;
    mark-reboot) event software_reboot_requested '{"code":"OWNER_REQUESTED"}' && sync;;
    *) exit 1;;
esac
