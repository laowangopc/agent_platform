#!/bin/bash
set -euo pipefail
root=/opt/yitong-uap/full
export GOMAXPROCS=2 GOPATH="$root/cache/gopath" GOCACHE="$root/cache/go-build" GOBIN="$root/toolchain/bin"
export GOPROXY=https://proxy.golang.org,direct GOFLAGS=-p=2
mkdir -p "$GOBIN"
curl --noproxy '*' -fLsS --connect-timeout 15 --max-time 600 https://go.dev/dl/go1.24.2.linux-amd64.tar.gz -o "$root/cache/go1.24.2.linux-amd64.tar.gz.partial"
mv "$root/cache/go1.24.2.linux-amd64.tar.gz.partial" "$root/cache/go1.24.2.linux-amd64.tar.gz"
tar -xzf "$root/cache/go1.24.2.linux-amd64.tar.gz" -C "$root/toolchain"
export PATH="$root/toolchain/go/bin:$PATH"
go install github.com/minio/minio@RELEASE.2025-04-22T22-12-26Z
go install github.com/minio/mc@RELEASE.2025-04-16T18-13-26Z
go version -m "$GOBIN/minio" > "$root/cache/minio-build-manifest.txt"
go version -m "$GOBIN/mc" > "$root/cache/mc-build-manifest.txt"
sha256sum "$GOBIN/minio" "$GOBIN/mc" > "$root/cache/object-store-sha256.txt"
