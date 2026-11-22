#!/bin/bash
set -euo pipefail
root=/opt/yitong-uap/full
src=$1
case "$src" in /opt/yitong-uap/full/releases/*) ;; *) exit 64;; esac
mkdir -p "$root/toolchain" "$root/cache/m2" "$root/cache/npm" "$root/runtime/dsh"
for input in node-v24.11.1-linux-x64.tar.xz maven-3.9.9.tar.gz; do
  tar -xf "$root/cache/$input" -C "$root/toolchain"
done
export PATH="$root/toolchain/node-v24.11.1-linux-x64/bin:$PATH"
export npm_config_cache="$root/cache/npm"
export npm_config_registry=https://registry.npmjs.org
export npm_config_audit=false npm_config_fund=false
mkdir -p "$src/platform/studio/node_modules"
cd "$src/platform/studio"
npm ci --ignore-scripts > "$root/incoming/studio-install.log" 2>&1
UAP_STUDIO_BASE=/platform/ npm run build > "$root/incoming/studio-build.log" 2>&1
# Harness / Super-agent versions come only from platform/collaboration/orchestration.lock.json.
python3 "$src/server/orchestration-runtime.py" --root "$root" install --source "$src" > "$root/incoming/dsh-install.log" 2>&1
for i in $(seq 1 300); do [ -f "$root/cache/microsoft-jdk-21.0.9-linux-x64.tar.gz" ] && break; sleep 2; done
tar -xzf "$root/cache/microsoft-jdk-21.0.9-linux-x64.tar.gz" -C "$root/toolchain"
export JAVA_HOME
JAVA_HOME=$(find "$root/toolchain" -maxdepth 1 -type d -name 'jdk-21*' | head -n 1)
test -x "$JAVA_HOME/bin/java"
export PATH="$JAVA_HOME/bin:$root/toolchain/apache-maven-3.9.9/bin:$PATH"
cd "$src/platform/core"
MAVEN_OPTS='-Xmx768m' mvn -B -ntp -Dmaven.repo.local="$root/cache/m2" test package > "$root/incoming/core-build.log" 2>&1
cd "$src/platform/semantic"
MAVEN_OPTS='-Xmx768m' mvn -B -ntp -Dmaven.repo.local="$root/cache/m2" test package > "$root/incoming/semantic-build.log" 2>&1
printf 'FULL_BUILD_COMPLETED\n'
