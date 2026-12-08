#!/usr/bin/env sh
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/libgodotsteam.macos.dylib"
clang -dynamiclib -O2 -Wall -Wextra \
  -arch arm64 -arch x86_64 \
  -I"$ROOT/loader/include" \
  "$ROOT/loader/mac/proxy_mac.c" \
  -o "$OUT"
lipo -info "$OUT"
