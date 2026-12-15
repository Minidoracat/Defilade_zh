#!/bin/bash
# Defilade 繁簡中文化（Defilade_zh）macOS 安裝工具：安裝、更新、切換遊戲語言、移除，全部用同一個指令。
#
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.sh)"
#
# 不顯示選單，直接安裝或更新（省略 --lang 時保留原本的語言設定；改成 --uninstall 則是移除）：
#
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.sh)" _ --target demo --no-menu --lang zh_TW
#
# 其他參數：--target all|demo|full、--game-dir <遊戲資料夾或 .app>、--zip <下載好的安裝檔，或 Safari 自動解開的資料夾>、--repo <owner/name>
# 只用 macOS 內建的指令：python3、strings、otool 在沒裝 Xcode 指令列工具的 Mac 上會跳出安裝提示。
# 寫成 macOS 內建的 bash 3.2 能跑的語法（不用關聯陣列、${x,,}、mapfile）。
set -u
unset CDPATH  # 設了 CDPATH 時 cd 會多印一行路徑，混進 $(cd … && pwd) 的結果

DYLIB="libgodotsteam.macos.template_release.universal.dylib"
MARKER="defilade_zh_loader_version"
STEAM="$HOME/Library/Application Support/Steam"
CACHE="$HOME/Library/Application Support/Godot/app_userdata/Defilade/defilade_zh"

REPO="Minidoracat/Defilade_zh"
# 鏡像（mirror/_worker.js）送出這份腳本時，把下一行換成它自己的網址：只有用鏡像指令的人（中國大陸連不上 GitHub）先走鏡像，
# 鏡像失敗再退回 GitHub。從 GitHub 下載的這份是空的，只連 GitHub
MIRROR=""
# Mac 正式版驗證前只提供原有的 Demo 包；恢復雙平台發版時清空。
MAC_TAG="v0.2.5"
LANG_ARG=""
NO_MENU=0
UNINSTALL=0
TARGET="all"
GAME_DIR=""
ZIP_PATH=""

if [ -t 1 ]; then C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_HEAD=$'\033[36m'; C_DIM=$'\033[90m'; C_END=$'\033[0m'
else C_OK=""; C_WARN=""; C_ERR=""; C_HEAD=""; C_DIM=""; C_END=""; fi

# 文字：t <鍵> [參數...]，%s 依序填入參數
t() {
    local key=$1 s=""
    shift
    case "$UI.$key" in
        tw.title) s="Defilade 中文化（Defilade_zh）安裝工具" ;;
        cn.title) s="Defilade 汉化（Defilade_zh）安装工具" ;;
        en.title) s="Defilade Chinese localization (Defilade_zh) installer" ;;
        tw.full | cn.full) s="正式版（Defilade）" ;;
        en.full) s="Full game (Defilade)" ;;
        tw.demo) s="試玩版（Defilade Demo）" ;;
        cn.demo) s="试玩版（Defilade Demo）" ;;
        en.demo) s="Defilade Demo" ;;
        tw.custom) s="指定目錄" ;;
        cn.custom) s="指定目录" ;;
        en.custom) s="Selected folder" ;;
        tw.pick_target) s="要管理哪個版本的中文化？" ;;
        cn.pick_target) s="要管理哪个版本的汉化？" ;;
        en.pick_target) s="Which game do you want to manage?" ;;
        tw.m_target) s="重選遊戲版本" ;;
        cn.m_target) s="重新选择游戏版本" ;;
        en.m_target) s="Choose another game" ;;
        tw.native_cn) s="正式版內建簡中，免裝補丁。請在遊戲的 Options → Language 選「简体中文」。" ;;
        cn.native_cn) s="正式版自带简体中文，无需安装补丁。请在游戏的 Options → Language 选择“简体中文”。" ;;
        en.native_cn) s="For official Simplified Chinese in the full game, select 简体中文 in Options > Language. No patch needed." ;;
        tw.demo_only) s="macOS %s 僅支援試玩版。正式版暫不安裝。v0.3.0 是 Windows 更新，可選「這版不再提醒」。" ;;
        cn.demo_only) s="macOS %s 仅支持试玩版。正式版暂不安装。v0.3.0 是 Windows 更新，可选“此版本不再提醒”。" ;;
        en.demo_only) s="macOS %s supports the demo only. No installation for the full game. You can skip the Windows-only v0.3.0 update notice." ;;
        tw.not_installed) s="尚未安裝中文化" ;;
        cn.not_installed) s="尚未安装汉化" ;;
        en.not_installed) s="Not installed" ;;
        tw.installed) s="已安裝 %s，遊戲語言：%s" ;;
        cn.installed) s="已安装 %s，游戏语言：%s" ;;
        en.installed) s="Installed %s, game language: %s" ;;
        tw.unknown_ver | cn.unknown_ver) s="（版本不明）" ;;
        en.unknown_ver) s="(unknown version)" ;;
        tw.latest | cn.latest) s="最新版本：%s" ;;
        en.latest) s="Latest version: %s" ;;
        tw.latest_fail) s="最新版本：查詢失敗（無法連線到 GitHub）" ;;
        cn.latest_fail) s="最新版本：查询失败（无法连接 GitHub）" ;;
        en.latest_fail) s="Latest version: lookup failed (cannot reach GitHub)" ;;
        tw.local_zip) s="安裝來源：%s" ;;
        cn.local_zip) s="安装来源：%s" ;;
        en.local_zip) s="Install source: %s" ;;
        tw.m_install) s="安裝中文化" ;;
        cn.m_install) s="安装汉化" ;;
        en.m_install) s="Install" ;;
        tw.m_update | cn.m_update) s="更新到 %s" ;;
        en.m_update) s="Update to %s" ;;
        tw.m_reinstall) s="重新安裝（已是最新版）" ;;
        cn.m_reinstall) s="重新安装（已是最新版）" ;;
        en.m_reinstall) s="Reinstall (already up to date)" ;;
        tw.m_lang) s="切換補丁語言" ;;
        cn.m_lang) s="切换补丁语言" ;;
        en.m_lang) s="Change patch language" ;;
        tw.m_uninstall) s="移除中文化" ;;
        cn.m_uninstall) s="移除汉化" ;;
        en.m_uninstall) s="Uninstall" ;;
        tw.m_ui) s="選單語言 / Menu language" ;;
        cn.m_ui) s="菜单语言 / Menu language" ;;
        en.m_ui) s="Menu language / 選單語言" ;;
        tw.m_quit) s="離開" ;;
        cn.m_quit) s="退出" ;;
        en.m_quit) s="Quit" ;;
        tw.prompt) s="請輸入選項" ;;
        cn.prompt) s="请输入选项" ;;
        en.prompt) s="Choose an option" ;;
        tw.invalid) s="沒有這個選項。" ;;
        cn.invalid) s="没有这个选项。" ;;
        en.invalid) s="No such option." ;;
        tw.press_enter) s="按 Enter 回到選單" ;;
        cn.press_enter) s="按 Enter 返回菜单" ;;
        en.press_enter) s="Press Enter to return to the menu" ;;
        tw.running) s="Defilade 正在執行，請先關閉遊戲。" ;;
        cn.running) s="Defilade 正在运行，请先关闭游戏。" ;;
        en.running) s="Defilade is running. Close the game first." ;;
        tw.not_found) s="在 Steam 遊戲庫找不到 Defilade（試玩版或正式版）。請用 --game-dir 指定遊戲資料夾。" ;;
        cn.not_found) s="在 Steam 游戏库找不到 Defilade（试玩版或正式版）。请用 --game-dir 指定游戏文件夹。" ;;
        en.not_found) s="Defilade (demo or full game) was not found in your Steam libraries. Use --game-dir to point to the game folder." ;;
        tw.bad_dir) s="指定的資料夾裡找不到 Defilade 的 .app：%s" ;;
        cn.bad_dir) s="指定的文件夹里找不到 Defilade 的 .app：%s" ;;
        en.bad_dir) s="No Defilade .app found in %s" ;;
        tw.pick_lang) s="要使用哪種補丁語言？" ;;
        cn.pick_lang) s="要使用哪种补丁语言？" ;;
        en.pick_lang) s="Which patch language do you want?" ;;
        tw.lang_auto) s="跟著 macOS 系統語言自動選擇（目前是 %s）" ;;
        cn.lang_auto) s="跟随 macOS 系统语言自动选择（目前是 %s）" ;;
        en.lang_auto) s="Follow the macOS language (currently %s)" ;;
        tw.lang_en) s="停用補丁，使用遊戲原本的語言" ;;
        cn.lang_en) s="停用补丁，使用游戏原本的语言" ;;
        en.lang_en) s="Disable the patch and use the game's own language" ;;
        tw.enter_default) s="（直接按 Enter 選 [%s]）" ;;
        cn.enter_default) s="（直接按 Enter 选 [%s]）" ;;
        en.enter_default) s=" (press Enter for [%s])" ;;
        tw.cancel | cn.cancel) s="取消" ;;
        en.cancel) s="Cancel" ;;
        tw.downloading) s="下載 %s..." ;;
        cn.downloading) s="下载 %s..." ;;
        en.downloading) s="Downloading %s..." ;;
        tw.sha_ok) s="下載完成，SHA-256 驗證通過（%s）" ;;
        cn.sha_ok) s="下载完成，SHA-256 校验通过（%s）" ;;
        en.sha_ok) s="Downloaded and SHA-256 verified (%s)" ;;
        tw.no_release) s="無法取得最新版本，請稍後再試。" ;;
        cn.no_release) s="无法获取最新版本，请稍后再试。" ;;
        en.no_release) s="Could not get the latest release, try again later." ;;
        tw.no_mac_pkg) s="最新版本（%s）還沒有 macOS 安裝檔。" ;;
        cn.no_mac_pkg) s="最新版本（%s）还没有 macOS 安装文件。" ;;
        en.no_mac_pkg) s="Release %s has no macOS package yet." ;;
        tw.sha_missing) s="SHA256SUMS.txt 裡找不到 %s 的雜湊值。" ;;
        cn.sha_missing) s="SHA256SUMS.txt 里找不到 %s 的哈希值。" ;;
        en.sha_missing) s="SHA256SUMS.txt has no hash for %s." ;;
        tw.sha_bad) s="SHA-256 驗證失敗！預期 %s，實際 %s。" ;;
        cn.sha_bad) s="SHA-256 校验失败！预期 %s，实际 %s。" ;;
        en.sha_bad) s="SHA-256 mismatch! Expected %s, got %s." ;;
        tw.bad_zip) s="安裝檔內容不完整（缺少載入器或 defilade_zh/bootstrap.gd）。" ;;
        cn.bad_zip) s="安装文件内容不完整（缺少加载器或 defilade_zh/bootstrap.gd）。" ;;
        en.bad_zip) s="The package is incomplete (missing the loader or defilade_zh/bootstrap.gd)." ;;
        tw.foreign) s="%s 是其他模組的檔案，為了不覆蓋它，已停止安裝。" ;;
        cn.foreign) s="%s 是其他模组的文件，为了不覆盖它，已停止安装。" ;;
        en.foreign) s="%s belongs to another mod; installation stopped so it is not overwritten." ;;
        tw.hardened) s="%s 啟用了程式庫驗證，這個中文化的載入方式無法使用，已停止安裝（遊戲沒有被修改）。" ;;
        cn.hardened) s="%s 启用了库验证，这个汉化的加载方式无法使用，已停止安装（游戏没有被修改）。" ;;
        en.hardened) s="%s enforces library validation, so the localization cannot load; installation stopped (the game was not changed)." ;;
        tw.unverified_sign) s="%s 的簽章方式和驗證過的版本不同，為了避免遊戲打不開，已停止安裝（遊戲沒有被修改）。請等中文化更新後再執行一次。" ;;
        cn.unverified_sign) s="%s 的签名方式和验证过的版本不同，为了避免游戏打不开，已停止安装（游戏没有被修改）。请等汉化更新后再运行一次。" ;;
        en.unverified_sign) s="%s is signed differently from the versions we have tested; installation stopped so the game keeps working (the game was not changed). Try again after the localization is updated." ;;
        tw.layout) s="%s 裡找不到原版的 Steam 元件，可能是遊戲更新改了檔案配置，已停止安裝。遊戲若無法啟動，請用同一個指令移除中文化。" ;;
        cn.layout) s="%s 里找不到原版的 Steam 组件，可能是游戏更新改了文件布局，已停止安装。游戏若无法启动，请用同一个命令移除汉化。" ;;
        en.layout) s="The original Steam component is missing from %s, maybe because a game update changed its layout; installation stopped. If the game does not start, run the same command to uninstall." ;;
        tw.download_fail) s="下載失敗，請檢查網路後再試一次。" ;;
        cn.download_fail) s="下载失败，请检查网络后再试一次。" ;;
        en.download_fail) s="Download failed. Check your network and try again." ;;
        tw.no_perm) s="macOS 不允許寫入 %s。請到「系統設定 → 隱私權與安全性 → App 管理」允許目前使用的終端機 App，重新開啟終端機後再執行一次。" ;;
        cn.no_perm) s="macOS 不允许写入 %s。请到“系统设置 → 隐私与安全性 → App 管理”允许当前使用的终端 App，重新打开终端后再运行一次。" ;;
        en.no_perm) s="macOS does not allow writing to %s. Allow your terminal app in System Settings › Privacy & Security › App Management, reopen the terminal and run this again." ;;
        tw.installed_to) s="已安裝到 %s（遊戲語言：%s；沒有修改任何遊戲原檔）" ;;
        cn.installed_to) s="已安装到 %s（游戏语言：%s；没有修改任何游戏原文件）" ;;
        en.installed_to) s="Installed to %s (game language: %s; no game files were modified)" ;;
        tw.done_install) s="完成！直接從 Steam 啟動遊戲即可。之後要更新，再執行同一個指令。" ;;
        cn.done_install) s="完成！直接从 Steam 启动游戏即可。之后要更新，再运行同一个命令。" ;;
        en.done_install) s="Done! Start the game from Steam. Run the same command again to update." ;;
        tw.need_install) s="還沒有安裝中文化，請先選 [1] 安裝。" ;;
        cn.need_install) s="还没有安装汉化，请先选 [1] 安装。" ;;
        en.need_install) s="The localization is not installed yet. Choose [1] to install it first." ;;
        tw.lang_set) s="下次啟動遊戲時生效：%s" ;;
        cn.lang_set) s="下次启动游戏时生效：%s" ;;
        en.lang_set) s="Next time you start the game: %s" ;;
        tw.confirm_remove) s="只移除 %s 的中文化與補丁設定？輸入 y 移除，按 Enter 取消" ;;
        cn.confirm_remove) s="仅移除 %s 的汉化和补丁设置？输入 y 移除，按 Enter 取消" ;;
        en.confirm_remove) s="Remove the patch and its settings from %s only? Type y to remove or press Enter to cancel" ;;
        tw.removed) s="已從 %s 移除中文化，遊戲恢復原版。" ;;
        cn.removed) s="已从 %s 移除汉化，游戏恢复原版。" ;;
        en.removed) s="Removed from %s; the game is back to the original." ;;
        tw.nothing_removed) s="%s 沒有中文化的檔案，不需要移除。" ;;
        cn.nothing_removed) s="%s 没有汉化的文件，不需要移除。" ;;
        en.nothing_removed) s="No localization files in %s; nothing to remove." ;;
        tw.skip_foreign) s="略過 %s（不是本模組的檔案）" ;;
        cn.skip_foreign) s="跳过 %s（不是本模组的文件）" ;;
        en.skip_foreign) s="Skipped %s (not ours)" ;;
        tw.error) s="發生錯誤：%s" ;;
        cn.error) s="发生错误：%s" ;;
        en.error) s="Error: %s" ;;
        tw.no_tty) s='選單需要從鍵盤輸入，請改用：/bin/bash -c "$(curl -fsSL %s/install.sh)"' ;;
        cn.no_tty) s='菜单需要从键盘输入，请改用：/bin/bash -c "$(curl -fsSL %s/install.sh)"' ;;
        en.no_tty) s='The menu needs keyboard input. Run: /bin/bash -c "$(curl -fsSL %s/install.sh)"' ;;
        tw.bad_arg) s="無法識別的參數：%s" ;;
        cn.bad_arg) s="无法识别的参数：%s" ;;
        en.bad_arg) s="Unknown argument: %s" ;;
        *.name_zh_TW) case "$UI" in tw) s="繁體中文" ;; cn) s="繁体中文" ;; *) s="Traditional Chinese" ;; esac ;;
        *.name_zh_CN) case "$UI" in tw) s="簡體中文（補丁譯文）" ;; cn) s="简体中文（补丁译文）" ;; *) s="Simplified Chinese (patch translation)" ;; esac ;;
        *.name_en) case "$UI" in tw) s="補丁已停用，使用遊戲原本的語言" ;; cn) s="补丁已停用，使用游戏原本的语言" ;; *) s="Patch disabled, using the game's own language" ;; esac ;;
    esac
    # shellcheck disable=SC2059 # 文字本身就是格式字串
    printf "$s" "$@"
}

say() { printf '%s\n' "$*"; }
ok() { printf '%s[✓] %s%s\n' "$C_OK" "$*" "$C_END"; }
warn() { printf '%s[!] %s%s\n' "$C_WARN" "$*" "$C_END"; }
die() { printf '%s[!] %s%s\n' "$C_ERR" "$(t error "$*")" "$C_END" >&2; exit 1; }

# 語言種類：cn、tw 或 en（和 mod/defilade_zh/bootstrap.gd 的 _normalize_lang 一致）
kind() {
    case "$1" in
        zh-Hans* | zh_Hans* | zh-CN* | zh_CN* | zh-SG* | zh_SG*) echo cn ;;
        zh*) echo tw ;;
        *) echo en ;;
    esac
}

# 遊戲設成 auto 時看 macOS 偏好語言的第一個（Godot 的 OS.get_locale 讀 NSLocale preferredLanguages）
LANGS=$(defaults read -g AppleLanguages 2>/dev/null | tr -d '()", ' | awk NF)
FIRST_LANG=$(printf '%s\n' "$LANGS" | head -n 1)
UI_KIND=$(kind "${FIRST_LANG:-${LANG:-en}}")
AUTO_GAME=zh_TW
[ "$UI_KIND" = cn ] && AUTO_GAME=zh_CN
# 選單語言：系統是英文、偏好語言清單裡有中文的人也給中文選單
SYS_KIND=$UI_KIND
if [ "$UI_KIND" = en ]; then
    ZH_LANG=$(printf '%s\n' "$LANGS" | grep '^zh' | head -n 1)
    [ -n "$ZH_LANG" ] && SYS_KIND=$(kind "$ZH_LANG")
fi
# 這種人若用簡中，auto 會選到繁中，所以預設改選簡中
DEFAULT_PICK=1
[ "$SYS_KIND" = cn ] && [ "$AUTO_GAME" != zh_CN ] && DEFAULT_PICK=3
UI=$SYS_KIND

lang_name() {
    case "$1" in
        auto) t lang_auto "$(t "name_$AUTO_GAME")" ;;
        zh_TW | zh_CN | en) t "name_$1" ;;
        *) printf '%s' "$1" ;;
    esac
}

# 有原版 libgodotsteam 的 .app 才是遊戲本體；已裝了載入器的也算（遊戲改版搬走原版後仍要能移除）。結果放 APP
app_of() {
    local a
    for a in "$1"/*.app; do
        if [ -f "$a/Contents/Frameworks/$DYLIB" ] || ours "$a/Contents/MacOS/$DYLIB"; then APP=$a; return 0; fi
    done
    return 1
}

# 每行「版本<TAB>遊戲資料夾<TAB>.app 路徑」。移除時還要知道未選中的版本是否使用快取。
find_games() {
    GAMES=""
    ALL_GAMES=""
    COMPLETE=0
    if [ -n "$GAME_DIR" ]; then
        local d=${GAME_DIR%/}
        case "$d" in *.app) d=$(dirname "$d") ;; esac
        d=$(cd "$d" 2>/dev/null && pwd) || die "$(t bad_dir "$GAME_DIR")"
        app_of "$d" || die "$(t bad_dir "$GAME_DIR")"
        GAMES="custom	$d	$APP"
        return
    fi
    local libs lib other id acf inst dir name row
    local -a libraries
    libraries=("$STEAM")
    libs=$(sed -n 's/^[[:space:]]*"path"[[:space:]]*"\(.*\)"[[:space:]]*$/\1/p' "$STEAM/steamapps/libraryfolders.vdf" 2>/dev/null)
    [ -n "$libs" ] && COMPLETE=1
    while IFS= read -r lib; do
        [ -n "$lib" ] || continue
        [ -d "$lib/steamapps" ] || { COMPLETE=0; continue; }
        # HOME 和 Steam 記錄的路徑可能經過不同的符號連結。
        for other in "${libraries[@]}"; do
            [ "$lib" -ef "$other" ] && continue 2
        done
        libraries+=("$lib")
    done <<< "$libs"
    for id in 5246700 5592220; do
        name=full
        [ "$id" = 5592220 ] && name=demo
        for lib in "${libraries[@]}"; do
            acf="$lib/steamapps/appmanifest_$id.acf"
            [ -f "$acf" ] || continue
            inst=$(sed -n 's/^[[:space:]]*"installdir"[[:space:]]*"\(.*\)"[[:space:]]*$/\1/p' "$acf" | head -n 1)
            dir="$lib/steamapps/common/$inst"
            [ -n "$inst" ] && app_of "$dir" || { COMPLETE=0; continue; }
            row="$name	$dir	$APP"$'\n'
            ALL_GAMES+="$row"
            if [ "$TARGET" = all ] || [ "$TARGET" = "$name" ]; then GAMES+="$row"; fi
        done
    done
    [ -n "$GAMES" ] || die "$(t not_found)"
}

ours() { [ -f "$1" ] && LC_ALL=C grep -q "$MARKER" "$1"; }

# config.cfg 的值（去掉引號）
cfg_get() {
    awk -v k="$2" '{ sub(/\r$/, "") } match($0, "^[ \t]*" k "[ \t]*=") { v = substr($0, RLENGTH + 1); gsub(/^[ \t"]+|[ \t"]+$/, "", v); print v; exit }' "$1" 2>/dev/null
}

# 把 $1（舊 config，可以不存在）裡的值寫回 $2 的同名鍵；$3 不是空字串時 lang 改成它
cfg_merge() {
    local old=$1
    [ -f "$old" ] || old=/dev/null
    awk -v newlang="$3" '
        function key(s) { if (match(s, /^[ \t]*[A-Za-z_]+[ \t]*=/)) { s = substr(s, 1, RLENGTH - 1); gsub(/[ \t]/, "", s); return s } return "" }
        { sub(/\r$/, "") }
        FILENAME == ARGV[1] { k = key($0); if (k != "") { v = $0; sub(/^[^=]*=[ \t]*/, "", v); sub(/[ \t]+$/, "", v); val[k] = v } next }
        { k = key($0); if (k == "lang" && newlang != "") print "lang = \"" newlang "\""; else if (k in val) print k " = " val[k]; else print }
    ' "$old" "$2" > "$2.tmp" && mv -f "$2.tmp" "$2"
}

# 一個遊戲的安裝狀態：ST_INSTALLED、ST_VERSION、ST_LANG
state() {
    ST_INSTALLED=0; ST_VERSION=""; ST_LANG=auto
    ours "$2/Contents/MacOS/$DYLIB" && [ -f "$1/defilade_zh/bootstrap.gd" ] || return 0
    ST_INSTALLED=1
    [ -f "$1/defilade_zh/VERSION" ] && ST_VERSION=$(tr -d ' \r\n' < "$1/defilade_zh/VERSION")
    local v
    v=$(cfg_get "$1/defilade_zh/config.cfg" lang)
    [ -n "$v" ] && ST_LANG=$v
    return 0
}

assert_game_closed() { ! pgrep -x Defilade >/dev/null 2>&1 || die "$(t running)"; }

# 能不能裝到這個 .app；不能時印出原因並回傳 1
installable() {
    local lib="$1/Contents/MacOS/$DYLIB" info flags
    if [ -e "$lib" ] && ! ours "$lib"; then warn "$(t foreign "$lib")"; return 1; fi
    # 遊戲改版把原版搬走時，載入器找不到它，連 Steam 元件都會壞
    if [ ! -f "$1/Contents/Frameworks/$DYLIB" ]; then warn "$(t layout "$1")"; return 1; fi
    info=$(codesign -dv --entitlements - "$1" 2>&1) || return 0  # 沒有簽章：只有測試用的假 app 會這樣
    # 例：flags=0x2(adhoc)、flags=0x10002(adhoc,runtime)
    flags=",$(printf '%s\n' "$info" | sed -n 's/.*flags=0x[0-9a-fA-F]*(\([^)]*\)).*/\1/p' | head -n 1),"
    # 只裝在實測過的 ad-hoc 簽章上：Developer ID 簽章或公證過的 app 加了檔案，系統會不會拒絕開啟還沒實測
    case "$flags" in *,adhoc,*) ;; *) warn "$(t unverified_sign "$1")"; return 1 ;; esac
    # 啟用 Hardened Runtime 的程式庫驗證時，ad-hoc 簽章的載入器載不進去，連 Steam 元件都會跟著壞
    case "$info" in *disable-library-validation*) return 0 ;; esac
    case "$flags" in *,runtime,* | *,library-validation,*) warn "$(t hardened "$1")"; return 1 ;; esac
    return 0
}

# 下載來源：有鏡像時先用鏡像（網址形狀和 github.com 相同），失敗再連 GitHub
# DEFILADE_ZH_RELEASES_URL 只給測試指到本機的假伺服器，可用空白隔開多個
sources() {
    local gh="https://github.com/$REPO/releases"
    [ -n "$MIRROR" ] && [ "$REPO" = Minidoracat/Defilade_zh ] && gh="$MIRROR/releases $gh"
    printf '%s' "${DEFILADE_ZH_RELEASES_URL:-$gh}"
}
# 最新版本的 tag：跟著 /releases/latest 的轉址走，不必解析 API 的 JSON；結果放 TAG
latest_tag() {
    local src url
    TAG=$MAC_TAG
    [ -z "$TAG" ] || return 0
    for src in $(sources); do
        url=$(curl -fsSLI --connect-timeout 10 -m 30 -o /dev/null -w '%{url_effective}' "$src/latest" 2>/dev/null) || continue
        case "$url" in */tag/*) TAG=${url##*/tag/}; return 0 ;; esac
    done
    return 1
}

# 下載 $1 存成 $2；HTTP 錯誤（例如 404）時用 $3 當訊息結束，斷線或逾時說下載失敗
fetch() {
    curl -fsSL --connect-timeout 10 --retry 2 -o "$2" "$1" 2>/dev/null
    case $? in 0) ;; 22) die "$3" ;; *) die "$(t download_fail)" ;; esac
}

# 從 $1 下載並驗證安裝檔；失敗時印出原因並結束（在子 shell 裡跑，由 get_package 換下一個來源）
download() {
    local zip="Defilade_zh-macos-$TAG.zip" expected actual
    fetch "$1/download/$TAG/$zip" "$WORK/$zip" "$(t no_mac_pkg "$TAG")"
    fetch "$1/download/$TAG/SHA256SUMS.txt" "$WORK/SHA256SUMS.txt" "$(t sha_missing "$zip")"
    expected=$(tr -d '\r' < "$WORK/SHA256SUMS.txt" | awk -v f="$zip" '{ n = $2; sub(/^\*/, "", n) } n == f && $1 ~ /^[0-9a-fA-F]+$/ && length($1) == 64 { print tolower($1); exit }')
    [ -n "$expected" ] || die "$(t sha_missing "$zip")"
    actual=$(shasum -a 256 "$WORK/$zip" | awk '{ print $1 }')
    [ "$actual" = "$expected" ] || die "$(t sha_bad "$expected" "$actual")"
}

# 下載並驗證安裝檔，來源逐一試；結果放 PKG
# shortcut: 鏡像不回應時下載會再等一次逾時才換下一個來源；有人回報再讓 latest_tag 記住可用的來源
get_package() {
    if [ -n "$ZIP_PATH" ]; then PKG=$ZIP_PATH; return; fi
    local zip="Defilade_zh-macos-$TAG.zip" src err rc=1
    printf '%s[…] %s%s\n' "$C_HEAD" "$(t downloading "$zip")" "$C_END"
    for src in $(sources); do
        err=$(download "$src" 2>&1) && { rc=0; break; }
    done
    [ "$rc" = 0 ] || { printf '%s\n' "$err" >&2; exit 1; }
    ok "$(t sha_ok "$TAG")"
    PKG="$WORK/$zip"
}

# 安裝或更新：保留原本 config.cfg 的設定；$1 不是空字串時語言改成它
do_install() {
    local new_lang=$1 name dir app lib mod new tmp stage="$WORK/stage" games=""
    assert_game_closed
    # 不能裝的遊戲印出原因後略過（例：正式版的簽章還沒驗證時，試玩版照裝）
    while IFS=$'\t' read -r name dir app <&3; do
        [ -n "$dir" ] || continue
        # 自訂路徑沒有 Steam 版本標籤，只接受可辨識的試玩版目錄。
        if [ -n "$MAC_TAG" ] && [ "$name" != demo ]; then
            if [ "$name" = full ] || [ "$TARGET" = full ] || [ "${dir##*/}" != "Defilade Demo" ]; then
                warn "$(t demo_only "$MAC_TAG")"
                continue
            fi
        fi
        installable "$app" && games="$games$name	$dir	$app
"
    done 3<<EOF
$GAMES
EOF
    [ -n "$games" ] || exit 1
    get_package
    if [ -d "$PKG" ]; then
        stage=$PKG  # Safari 預設會把下載的 zip 自動解開成資料夾
    else
        rm -rf "$stage"
        mkdir -p "$stage" && unzip -q -o "$PKG" -d "$stage" || die "$(t bad_zip)"
    fi
    [ -f "$stage/$DYLIB" ] && [ -f "$stage/defilade_zh/bootstrap.gd" ] || die "$(t bad_zip)"
    while IFS=$'\t' read -r name dir app <&3; do
        [ -n "$dir" ] || continue
        lib="$app/Contents/MacOS/$DYLIB"
        mod="$dir/defilade_zh"
        new="$dir/.defilade_zh.new"
        # 新資料完整放到旁邊再換上，複製到一半失敗時舊的安裝和設定都還在；載入器最後才放，
        # 載入器寫不進去時，全新安裝的遊戲照常是原版
        rm -rf "$new"
        if ! cp -R "$stage/defilade_zh" "$new" 2>/dev/null; then
            rm -rf "$new" 2>/dev/null
            die "$(t no_perm "$dir")"
        fi
        cfg_merge "$mod/config.cfg" "$new/config.cfg" "$new_lang"
        rm -rf "$mod" && mv "$new" "$mod" || die "$(t no_perm "$dir")"
        # 換新檔而不是原地覆寫：Apple Silicon 會記住載入過的檔案簽章，原地改內容下次啟動會被系統結束
        tmp="$app/Contents/MacOS/.$DYLIB.new"
        if ! { cp "$stage/$DYLIB" "$tmp" 2>/dev/null && mv -f "$tmp" "$lib"; }; then
            rm -f "$tmp" 2>/dev/null
            die "$(t no_perm "$app")"
        fi
        xattr -dr com.apple.quarantine "$lib" "$mod" 2>/dev/null
        state "$dir" "$app"
        ok "$(t installed_to "$dir" "$(lang_name "$ST_LANG")")"
    done 3<<EOF
$games
EOF
    say ""
    printf '%s%s%s\n' "$C_WARN" "$(t done_install)" "$C_END"
}

set_game_lang() {
    local name dir app
    assert_game_closed
    while IFS=$'\t' read -r name dir app <&3; do
        [ -n "$dir" ] || continue
        state "$dir" "$app"
        [ "$ST_INSTALLED" = 1 ] && cfg_merge /dev/null "$dir/defilade_zh/config.cfg" "$1"
    done 3<<EOF
$GAMES
EOF
    ok "$(t lang_set "$(lang_name "$1")")"
}

do_uninstall() {
    local name dir app lib mod found
    assert_game_closed
    while IFS=$'\t' read -r name dir app <&3; do
        [ -n "$dir" ] || continue
        lib="$app/Contents/MacOS/$DYLIB"
        mod="$dir/defilade_zh"
        found=0
        if [ -e "$lib" ] && ! ours "$lib"; then
            warn "$(t skip_foreign "$lib")"
        elif [ -e "$lib" ]; then
            rm -f "$lib" || die "$(t no_perm "$app")"
            found=1
        fi
        rm -f "$app/Contents/MacOS/.$DYLIB.new" 2>/dev/null
        rm -rf "$dir/.defilade_zh.new" 2>/dev/null
        if [ -e "$mod" ]; then rm -rf "$mod" || die "$(t no_perm "$dir")"; found=1; fi
        if [ "$found" = 1 ]; then ok "$(t removed "$dir")"; else say "$(t nothing_removed "$dir")"; fi
    done 3<<EOF
$GAMES
EOF
    [ "$COMPLETE" = 1 ] || return 0
    while IFS=$'\t' read -r name dir app; do
        [ -n "$dir" ] && [ -e "$dir/defilade_zh" ] && return 0
    done <<< "$ALL_GAMES"
    rm -rf "$CACHE"
}

# 讀一行輸入；沒有輸入可讀（例如用 curl | bash 執行）就說明正確用法後結束
ask() {
    printf '%s: ' "$1"
    if ! IFS= read -r ANSWER; then
        say ""
        die "$(t no_tty "${MIRROR:-https://raw.githubusercontent.com/$REPO/main}")"
    fi
    ANSWER=$(printf '%s' "$ANSWER" | tr -d '[:space:]')
}

# 選遊戲語言；結果放 PICKED（zh_TW／zh_CN／auto／en），取消時是空字串
select_game_lang() {
    say ""
    printf '%s%s%s\n' "$C_HEAD" "$(t pick_lang)" "$C_END"
    say "  [1] $(lang_name auto)"
    say "  [2] $(t name_zh_TW)"
    say "  [3] $(t name_zh_CN)"
    say "  [4] $(t lang_en)"
    say "  [0] $(t cancel)"
    while :; do
        ask "$(t prompt)$(t enter_default "$DEFAULT_PICK")"
        [ -n "$ANSWER" ] || ANSWER=$DEFAULT_PICK
        case "$ANSWER" in
            1) PICKED=auto; return ;;
            2) PICKED=zh_TW; return ;;
            3) PICKED=zh_CN; return ;;
            4) PICKED=en; return ;;
            0) PICKED=""; return ;;
        esac
        warn "$(t invalid)"
    done
}

show_menu() {
    local name dir app label choice row prefix title i count=0 selected=0
    local -a choices
    while IFS= read -r row; do
        [ -n "$row" ] || continue
        count=$((count + 1))
        choices[count]=$row
    done <<< "$GAMES"
    [ "$count" = 1 ] && selected=1
    TAG=""
    while :; do
        [ -t 1 ] && printf '\033[H\033[2J'
        printf '%s============================================================%s\n' "$C_HEAD" "$C_END"
        printf '%s  %s%s\n' "$C_HEAD" "$(t title)" "$C_END"
        printf '%s============================================================%s\n' "$C_HEAD" "$C_END"
        [ "$selected" = 0 ] && say "$(t pick_target)"
        for ((i=1; i<=count; i++)); do
            [ "$selected" = 0 ] || [ "$selected" = "$i" ] || continue
            IFS=$'\t' read -r name dir app <<< "${choices[i]}"
            state "$dir" "$app"
            prefix=""
            [ "$selected" = 0 ] && prefix="[$i] "
            title="$(t "$name")  $dir"
            say "  $prefix$title"
            if [ "$ST_INSTALLED" = 1 ]; then
                printf '    %s%s%s\n' "$C_OK" "$(t installed "${ST_VERSION:-$(t unknown_ver)}" "$(lang_name "$ST_LANG")")" "$C_END"
            else
                printf '    %s%s%s\n' "$C_DIM" "$(t not_installed)" "$C_END"
            fi
        done
        if [ "$selected" != 0 ]; then
            GAMES=${choices[selected]}
            [ "$name" = demo ] || say "$(t native_cn)"
            [ -z "$MAC_TAG" ] || say "$(t demo_only "$MAC_TAG")"
            [ -n "$ZIP_PATH" ] || [ -n "$TAG" ] || latest_tag
            if [ -n "$ZIP_PATH" ]; then say "  $(t local_zip "$ZIP_PATH")"
            elif [ -n "$TAG" ]; then say "  $(t latest "$TAG")"
            else warn "$(t latest_fail)"; fi
            say ""
            if [ "$ST_INSTALLED" = 0 ] || [ -z "$TAG" ]; then label=$(t m_install)
            elif [ "$ST_VERSION" = "$TAG" ]; then label=$(t m_reinstall)
            else label=$(t m_update "$TAG"); fi
            say "  [1] $label"
            say "  [2] $(t m_lang)"
            say "  [3] $(t m_uninstall)"
            [ "$count" = 1 ] || say "  [T] $(t m_target)"
        fi
        say "  [L] $(t m_ui)"
        say "  [Q] $(t m_quit)"
        say ""
        ask "$(t prompt)"
        choice=$(printf '%s' "$ANSWER" | tr '[:lower:]' '[:upper:]')
        case "$choice" in
            Q) return ;;
            L)
                say "  [1] 繁體中文   [2] 简体中文   [3] English"
                ask ">"
                case "$ANSWER" in 1) UI=tw ;; 2) UI=cn ;; 3) UI=en ;; esac
                continue
                ;;
        esac
        if [ "$selected" = 0 ]; then
            for ((i=1; i<=count; i++)); do
                if [ "$choice" = "$i" ]; then selected=$i; continue 2; fi
            done
            warn "$(t invalid)"
            ask "$(t press_enter)"
            continue
        fi
        case "$choice" in
            T) if [ "$count" -gt 1 ]; then selected=0; continue; else warn "$(t invalid)"; fi ;;
            1)
                if [ -z "$ZIP_PATH" ] && [ -z "$TAG" ]; then warn "$(t no_release)"
                else
                    PICKED=""
                    if [ "$ST_INSTALLED" = 0 ]; then
                        select_game_lang
                        [ -n "$PICKED" ] || continue
                    fi
                    # 子行程裡執行：出錯時只結束這個動作，回到選單
                    ( do_install "$PICKED" )
                fi
                ;;
            2)
                if [ "$ST_INSTALLED" = 0 ]; then warn "$(t need_install)"
                else
                    select_game_lang
                    [ -n "$PICKED" ] && ( set_game_lang "$PICKED" )
                fi
                ;;
            3)
                ask "$(t confirm_remove "$title")"
                case "$ANSWER" in y | Y) ( do_uninstall ) ;; esac
                ;;
            *) warn "$(t invalid)" ;;
        esac
        say ""
        ask "$(t press_enter)"
    done
}

main() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --lang) LANG_ARG=${2:-}; shift ;;
            --no-menu) NO_MENU=1 ;;
            --uninstall) UNINSTALL=1 ;;
            --target) TARGET=${2:-}; shift ;;
            --game-dir) GAME_DIR=${2:-}; shift ;;
            --zip) ZIP_PATH=${2:-}; shift ;;
            --repo) REPO=${2:-}; shift ;;
            *) die "$(t bad_arg "$1")" ;;
        esac
        shift
    done
    case "$LANG_ARG" in "" | auto | zh_TW | zh_CN | en) ;; *) die "$(t bad_arg "--lang $LANG_ARG")" ;; esac
    case "$TARGET" in all | demo | full) ;; *) die "$(t bad_arg "--target $TARGET")" ;; esac
    [ "$REPO" = Minidoracat/Defilade_zh ] || MAC_TAG=""
    if [ -d "$ZIP_PATH" ]; then
        ZIP_PATH=$(cd "$ZIP_PATH" && pwd)
    elif [ -n "$ZIP_PATH" ]; then
        [ -f "$ZIP_PATH" ] || die "$(t bad_zip)"
        ZIP_PATH=$(cd "$(dirname "$ZIP_PATH")" && pwd)/$(basename "$ZIP_PATH")
    fi

    WORK=$(mktemp -d "${TMPDIR:-/tmp}/defilade_zh.XXXXXX") || exit 1
    trap 'rm -rf "$WORK"' EXIT
    find_games
    if [ "$UNINSTALL" = 1 ]; then
        do_uninstall
    elif [ "$NO_MENU" = 1 ] || [ -n "$LANG_ARG" ]; then
        if [ -z "$ZIP_PATH" ]; then latest_tag || die "$(t no_release)"; fi
        do_install "$LANG_ARG"
    else
        show_menu
    fi
}

main "$@"
