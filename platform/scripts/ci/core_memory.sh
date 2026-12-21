#!/usr/bin/env bash
# CI diagnostics: record how Core's JVM sizes itself and how its memory grows while a job runs.
#
#   platform/scripts/ci/core_memory.sh <core-container> <output-file> [interval-seconds]
#
# A container memory kill leaves no log line in Core, so the job keeps this record instead: once, the JVM's own view of
# the container (detected limit, chosen collector, heap cap) and the host (kernel, CPUs, memory, transparent huge pages);
# then every interval the container's usage, the Java process's resident memory and, when the runner has a JDK, the
# heap's committed and used sizes. Runs until the job ends; every probe is best effort and never fails the job.
set -u
container="$1"
out="$2"
interval="${3:-15}"
mkdir -p "$(dirname "$out")"
jcmd_bin=""
for home in "${JAVA_HOME_21_X64:-}" "${JAVA_HOME:-}"; do
  if [ -n "$home" ] && [ -x "$home/bin/jcmd" ]; then jcmd_bin="$home/bin/jcmd"; break; fi
done
{
  echo "== host"
  uname -r
  nproc
  grep -E 'MemTotal|MemAvailable' /proc/meminfo
  echo "thp: $(cat /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null)"
  docker info --format 'docker {{.ServerVersion}} cgroup {{.CgroupVersion}} {{.CgroupDriver}}' 2>/dev/null
  echo "== container limit and JVM ergonomics (a second JVM in the same container)"
  docker exec "$container" sh -c 'cat /sys/fs/cgroup/memory.max 2>/dev/null || cat /sys/fs/cgroup/memory/memory.limit_in_bytes' 2>&1
  flags='MaxHeapSize|InitialHeapSize|MaxRAM | Use(Serial|G1|Parallel|Z)GC '
  echo "-- the JDK's own detection"
  docker exec "$container" java -XX:MaxRAMPercentage=60 -XX:+PrintFlagsFinal -Xlog:os+container=debug -version 2>&1 \
    | grep -E "os,container|$flags" | grep -vE 'GC +=? *false'
  echo "-- through the image's entrypoint (limit passed as -XX:MaxRAM)"
  docker exec "$container" sh /usr/local/bin/uap-jvm-entrypoint.sh -XX:MaxRAMPercentage=60 -XX:+PrintFlagsFinal -version 2>&1 \
    | grep -E "$flags" | grep -vE 'GC +=? *false'
  echo "jcmd: ${jcmd_bin:-none}"
  echo "== samples"
} >>"$out" 2>&1
while true; do
  pid=$(docker inspect -f '{{.State.Pid}}' "$container" 2>/dev/null || echo 0)
  line="$(date -u +%H:%M:%S) pid=$pid"
  line="$line usage=$(docker stats --no-stream --format '{{.MemUsage}}' "$container" 2>/dev/null | tr -d ' ')"
  if [ "$pid" != "0" ] && [ -r "/proc/$pid/status" ]; then
    line="$line $(grep -E '^(VmRSS|RssAnon|Threads):' "/proc/$pid/status" | awk '{printf "%s%s ", $1, $2}')"
    huge=$(sudo awk '/^AnonHugePages:/ {print $2}' "/proc/$pid/smaps_rollup" 2>/dev/null)
    line="$line AnonHugePages:${huge:-?}"
    if [ -n "$jcmd_bin" ]; then
      heap=$(sudo timeout 20 "$jcmd_bin" "$pid" GC.heap_info 2>/dev/null | grep -oE 'total [0-9]+K, used [0-9]+K' \
        | awk '{gsub(/[K,]/, ""); t += $2; u += $4} END {if (NR) printf "heapTotalMB=%d heapUsedMB=%d", t / 1024, u / 1024}')
      line="$line ${heap:-heap=?}"
    fi
  fi
  echo "$line" >>"$out"
  sleep "$interval"
done
