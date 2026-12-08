#!/bin/sh
# 編譯 macOS 載入器（Universal 2，macOS 11 以上）並自檢。
# 載入器一旦載不起來，遊戲的 GodotSteam 也跟著載入失敗，所以架構、相依、匯出與簽章都要對。
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME=libgodotsteam.macos.template_release.universal.dylib
OUT="$ROOT/dist/$NAME"
mkdir -p "$ROOT/dist"
# 安裝名稱和遊戲原檔不同，dlopen 原檔時才不會拿回這一顆
clang -dynamiclib -O2 -Wall -Wextra -Werror -fvisibility=hidden \
  -arch arm64 -arch x86_64 -mmacosx-version-min=11.0 \
  -install_name @rpath/libdefilade_zh_loader.dylib \
  -I"$ROOT/loader/include" "$ROOT/loader/mac/proxy_mac.c" -o "$OUT"
codesign --force --sign - "$OUT"

[ "$(lipo -archs "$OUT" | tr ' ' '\n' | sort | xargs)" = "arm64 x86_64" ] || { echo "unexpected archs: $(lipo -archs "$OUT")" >&2; exit 1; }
deps="$(otool -L "$OUT" | grep "^$(printf '\t')" | grep -v -e '@rpath/libdefilade_zh_loader.dylib' -e '/usr/lib/libSystem.B.dylib' || true)"
[ -z "$deps" ] || { echo "unexpected dependencies:$deps" >&2; exit 1; }
[ "$(nm -gU "$OUT" | awk '{print $3}' | sort -u | xargs)" = "_defilade_zh_loader_version _godotsteam_init" ] || { echo "unexpected exports" >&2; nm -gU "$OUT" >&2; exit 1; }
codesign -v "$OUT"
echo "OK $OUT"
