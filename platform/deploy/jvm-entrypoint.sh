#!/bin/sh
# Start a JVM sized by the container's memory limit, even when the JDK does not detect that limit itself.
#
#   sh /usr/local/bin/uap-jvm-entrypoint.sh <java arguments...>
#
# The JDK reads the limit from cgroups and applies -XX:MaxRAMPercentage to it. On some hosts it does not find it: on
# the Ubuntu 26.04 CI runner (kernel 7.0, cgroup v2, systemd driver) JDK 21.0.9 sized Core's heap from the host's 16 GB
# (MaxHeapSize 10 GB, G1) although memory.max held 1500m, and the container limit killed it (2026-12-18). This script
# reads the limit (cgroup v2, then v1) and passes it as -XX:MaxRAM, so the percentages apply to the container limit
# either way. Without a limit below the host's memory it passes nothing and the JVM decides as before.
limit=""
if [ -r /sys/fs/cgroup/memory.max ]; then
  limit=$(cat /sys/fs/cgroup/memory.max)
elif [ -r /sys/fs/cgroup/memory/memory.limit_in_bytes ]; then
  limit=$(cat /sys/fs/cgroup/memory/memory.limit_in_bytes)
fi
host_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null)
case "$limit" in
  ''|*[!0-9]*) ;;
  *)
    # Compare in KiB: an unlimited cgroup v1 value (about 2^63) does not fit shell arithmetic once multiplied.
    if [ -n "$host_kb" ] && [ "${#limit}" -le 15 ] && [ $((limit / 1024)) -lt "$host_kb" ]; then
      set -- "-XX:MaxRAM=$limit" "$@"
    fi
    ;;
esac
exec java "$@"
