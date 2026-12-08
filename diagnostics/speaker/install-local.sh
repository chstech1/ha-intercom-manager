#!/bin/sh
# Run manually ON THE SPARE SPEAKER after reviewing its identity. No remote deployment.
set -eu
umask 077
[ "$(id -u)" = 0 ] || exit 1
[ "$#" = 1 ] || { echo 'Usage: sh install-local.sh EXPECTED_SPARE_SPEAKER_SERIAL' >&2; exit 1; }
case "$1" in ''|*[!A-Za-z0-9_-]*) exit 1;; esac
[ "$(cat /proc/sys/kernel/hostname)" = "$1" ] || { echo 'Spare speaker identity mismatch' >&2; exit 1; }
kit=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
cd "$kit"
sha256sum -c SHA256SUMS >/dev/null
[ "$(df -Pk /data | awk 'END {print $4}')" -ge 49152 ] || { echo 'Need 48 MiB free for diagnostic reserve' >&2; exit 1; }
state=/data/intercom-diagnostics
service=/etc/init.d/S97intercom-diagnostics
[ ! -L "$state" ] && [ ! -e "$service" ] && [ ! -L "$service" ] || { echo 'Existing diagnostics require explicit review' >&2; exit 1; }
[ ! -e "$state/collector.sh" ] && [ ! -L "$state/collector.sh" ] || exit 1
mkdir -p "$state"
chmod 700 "$state"
cp collector.sh "$state/collector.sh"
chmod 700 "$state/collector.sh"
cp S97intercom-diagnostics "$service"
chmod 700 "$service"
sync
/bin/sh "$service" start
echo 'Diagnostic sidecar started. Native application, S98, S99 and pairing were not changed.'
