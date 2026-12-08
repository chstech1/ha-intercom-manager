#!/bin/sh
# Stop and archive the lab sidecar, preserving all collected evidence.
set -eu
umask 077
[ "$(id -u)" = 0 ] && [ "$#" = 1 ] || exit 1
case "$1" in ''|*[!A-Za-z0-9_-]*) exit 1;; esac
[ "$(cat /proc/sys/kernel/hostname)" = "$1" ] || exit 1
service=/etc/init.d/S97intercom-diagnostics
[ -f "$service" ] && [ ! -L "$service" ] || exit 1
kit=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
[ "$(sha256sum "$kit/S97intercom-diagnostics" | cut -c1-64)" = "$(sha256sum "$service" | cut -c1-64)" ] || exit 1
/bin/sh "$service" stop
archive=$(mktemp -d /data/intercom-diagnostics-archive.XXXXXX)
chmod 700 "$archive"
mv "$service" "$archive/S97intercom-diagnostics"
mv /data/intercom-diagnostics/collector.sh "$archive/collector.sh"
sync
echo "Collector archived in $archive; journals retained in /data/intercom-diagnostics."
