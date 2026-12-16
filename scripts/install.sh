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
LANG_ARG=""
NO_MENU=0
UNINSTALL=0
TARGET="all"
GAME_DIR=""
ZIP_PATH=""

C_OK=""; C_WARN=""; C_ERR=""; C_HEAD=""; C_LATEST=""; C_MUTED=""; C_END=""
if [ -t 1 ] && [ "${TERM:-}" != dumb ] && [ -z "${NO_COLOR:-}" ]; then
    C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_HEAD=$'\033[36m'
    C_LATEST=$'\033[96m'; C_MUTED=$'\033[90m'; C_END=$'\033[0m'
fi

# 文字：t <鍵> [參數...]，%s 依序填入參數
t() {
    local key=$1 s=""
    shift
    case "$UI.$key" in
        tw.title) s="Defilade 中文化安裝工具" ;;
        cn.title) s="Defilade 汉化安装工具" ;;
        en.title) s="Defilade Chinese localization installer" ;;
        tw.full | cn.full) s="正式版" ;;
        en.full) s="Full game" ;;
        tw.demo) s="試玩版" ;;
        cn.demo) s="试玩版" ;;
        en.demo) s="Defilade Demo" ;;
        tw.custom) s="指定目錄" ;;
        cn.custom) s="指定目录" ;;
        en.custom) s="Selected folder" ;;
        tw.pick_target) s="要管理哪個遊戲版本？" ;;
        cn.pick_target) s="请选择游戏版本：" ;;
        en.pick_target) s="Which game do you want to manage?" ;;
        tw.m_target) s="重選遊戲版本" ;;
        cn.m_target) s="重新选择游戏版本" ;;
        en.m_target) s="Choose another game" ;;
        tw.disable_first) s="改用官方簡中：先選 [2] 再選 [4] 停用補丁，然後重開遊戲。" ;;
        cn.disable_first) s="改用官方简中：先选 [2] 再选 [4] 停用补丁，然后重启游戏。" ;;
        en.disable_first) s="For official Simplified Chinese, disable the patch with [2] then [4] and restart." ;;
        tw.native_cn) s="正式版內建簡中，免裝補丁。在 Options > Language 選「简体中文」。" ;;
        cn.native_cn) s="正式版自带简体中文，无需安装补丁。在 Options > Language 选择“简体中文”。" ;;
        en.native_cn) s="Select 简体中文 in Options > Language. No patch needed." ;;
        tw.demo_only) s="macOS %s 僅支援試玩版。正式版請下載 v0.3.1 或更新版。" ;;
        cn.demo_only) s="macOS %s 仅支持试玩版。正式版请下载 v0.3.1 或更新版本。" ;;
        en.demo_only) s="macOS %s supports the demo only. For the full game, download v0.3.1 or later." ;;
        tw.not_installed) s="尚未安裝中文化" ;;
        cn.not_installed) s="尚未安装汉化补丁" ;;
        en.not_installed) s="Not installed" ;;
        tw.installed) s="已安裝 %s" ;;
        cn.installed) s="已安装 %s" ;;
        en.installed) s="Installed %s" ;;
        tw.patch_lang) s="補丁語言：%s" ;;
        cn.patch_lang) s="补丁语言：%s" ;;
        en.patch_lang) s="Patch language: %s" ;;
        tw.unknown_ver) s="版本不明" ;;
        cn.unknown_ver) s="版本未知" ;;
        en.unknown_ver) s="Unknown version" ;;
        tw.checking) s="正在查詢補丁最新版…" ;;
        cn.checking) s="正在查询补丁最新版…" ;;
        en.checking) s="Checking for the latest patch…" ;;
        tw.latest) s="補丁最新版：%s" ;;
        cn.latest) s="补丁最新版：%s" ;;
        en.latest) s="Latest patch: %s" ;;
        tw.latest_fail) s="無法查詢補丁最新版。" ;;
        cn.latest_fail) s="无法查询补丁最新版。" ;;
        en.latest_fail) s="Could not check for the latest patch." ;;
        tw.retry) s="重新查詢" ;;
        cn.retry) s="重新查询" ;;
        en.retry) s="Check again" ;;
        tw.update | cn.update) s="有新版" ;;
        en.update) s="New version available" ;;
        tw.current | cn.current) s="已是最新版" ;;
        en.current) s="Up to date" ;;
        tw.newer) s="本機版本較新" ;;
        cn.newer) s="本地版本较新" ;;
        en.newer) s="Local version is newer" ;;
        tw.local_zip) s="安裝來源：%s" ;;
        cn.local_zip) s="安装来源：%s" ;;
        en.local_zip) s="Install source: %s" ;;
        tw.m_local) s="使用本機檔案安裝中文化" ;;
        cn.m_local) s="从本地安装包安装汉化补丁" ;;
        en.m_local) s="Install from local package" ;;
        tw.m_local_again) s="使用本機檔案重新安裝" ;;
        cn.m_local_again) s="从本地安装包重新安装" ;;
        en.m_local_again) s="Reinstall from local package" ;;
        tw.m_install) s="安裝中文化 %s" ;;
        cn.m_install) s="安装汉化补丁 %s" ;;
        en.m_install) s="Install %s" ;;
        tw.m_update) s="更新到 %s（保留設定）" ;;
        cn.m_update) s="更新到 %s（保留设置）" ;;
        en.m_update) s="Update to %s (keep settings)" ;;
        tw.m_reinstall) s="重新安裝 %s" ;;
        cn.m_reinstall) s="重新安装 %s" ;;
        en.m_reinstall) s="Reinstall %s" ;;
        tw.m_replace) s="改裝 %s" ;;
        cn.m_replace) s="改装为 %s" ;;
        en.m_replace) s="Replace with %s" ;;
        tw.confirm_replace) s="可能會降版。%s？輸入 y 確認，按 Enter 取消" ;;
        cn.confirm_replace) s="可能会降级。%s？输入 y 确认，按 Enter 取消" ;;
        en.confirm_replace) s="This could downgrade the patch. %s? Type y to confirm or press Enter to cancel" ;;
        tw.m_lang) s="切換補丁語言或停用補丁" ;;
        cn.m_lang) s="切换补丁语言或停用补丁" ;;
        en.m_lang) s="Change patch language or disable the patch" ;;
        tw.m_uninstall) s="移除中文化與設定" ;;
        cn.m_uninstall) s="卸载汉化补丁并删除设置" ;;
        en.m_uninstall) s="Uninstall and remove settings" ;;
        tw.m_clean) s="清除殘留檔案與設定" ;;
        cn.m_clean) s="清理残留文件和设置" ;;
        en.m_clean) s="Clean up leftover files and settings" ;;
        tw.m_ui) s="選單語言 / Menu language" ;;
        cn.m_ui) s="菜单语言 / Menu language" ;;
        en.m_ui) s="Menu language / 選單語言" ;;
        tw.m_quit) s="離開" ;;
        cn.m_quit) s="退出" ;;
        en.m_quit) s="Quit" ;;
        tw.prompt) s="輸入選項後按 Enter" ;;
        cn.prompt) s="输入选项后按 Enter" ;;
        en.prompt) s="Enter an option and press Enter" ;;
        tw.valid_keys) s="可用按鍵：%s" ;;
        cn.valid_keys) s="可用按键：%s" ;;
        en.valid_keys) s="Available keys: %s" ;;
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
        cn.pick_lang) s="请选择补丁语言：" ;;
        en.pick_lang) s="Which patch language do you want?" ;;
        tw.lang_auto) s="自動（目前為%s）" ;;
        cn.lang_auto) s="自动（当前为%s）" ;;
        en.lang_auto) s="Automatic (currently %s)" ;;
        tw.follow) s="跟隨系統（目前為%s）" ;;
        cn.follow) s="跟随系统（当前为%s）" ;;
        en.follow) s="Follow system language (currently %s)" ;;
        tw.simplified) s="簡體中文（補丁譯文）" ;;
        cn.simplified) s="简体中文（补丁译文）" ;;
        en.simplified) s="Simplified Chinese (patch translation)" ;;
        tw.lang_en) s="停用補丁，使用遊戲原本的語言" ;;
        cn.lang_en) s="停用补丁，使用游戏原本的语言" ;;
        en.lang_en) s="Disable the patch and use the game's own language" ;;
        tw.enter_default) s="請輸入選項（按 Enter 選 [%s]）" ;;
        cn.enter_default) s="请输入选项（按 Enter 选 [%s]）" ;;
        en.enter_default) s="Choose an option (press Enter for [%s])" ;;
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
        tw.installed_to) s="已安裝到 %s（補丁語言：%s；沒有修改任何遊戲原檔）" ;;
        cn.installed_to) s="已安装到 %s（补丁语言：%s；没有修改任何游戏原文件）" ;;
        en.installed_to) s="Installed to %s (patch language: %s; no game files were modified)" ;;
        tw.done_install) s="完成！直接從 Steam 啟動遊戲即可。之後要更新，再執行同一個指令。" ;;
        cn.done_install) s="完成！直接从 Steam 启动游戏即可。之后要更新，再运行同一个命令。" ;;
        en.done_install) s="Done! Start the game from Steam. Run the same command again to update." ;;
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
        *.name_zh_CN) case "$UI" in tw) s="簡體中文" ;; cn) s="简体中文" ;; *) s="Simplified Chinese" ;; esac ;;
        *.name_en) case "$UI" in tw) s="補丁已停用，使用遊戲原本的語言" ;; cn) s="补丁已停用，使用游戏原本的语言" ;; *) s="Patch disabled, using the game's own language" ;; esac ;;
    esac
    # shellcheck disable=SC2059 # 文字本身就是格式字串
    printf "$s" "$@"
}

say() { printf '%s\n' "$*"; }
menu_key() { printf '%s[%s]%s ' "$C_HEAD" "$1" "$C_END"; }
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
VERSION_PATTERN='^v[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}$'

# 選單首輪共用 3 秒，鏡像占 1 秒；非互動安裝保持原本的逾時。
latest_tag() {
    local src url endpoints timeout=30
    TAG=""
    endpoints=$(sources)
    if [ "${1:-}" = menu ]; then
        case "$endpoints" in *" "*) timeout=1 ;; *) timeout=3 ;; esac
    fi
    for src in $endpoints; do
        if url=$(curl -fsSLI --connect-timeout 10 -m "$timeout" -o /dev/null -w '%{url_effective}' "$src/latest" 2>/dev/null); then
            if [[ "$url" = */tag/* ]] && { [ "${1:-}" != menu ] || [[ "${url##*/tag/}" =~ $VERSION_PATTERN ]]; }; then
                TAG=${url##*/tag/}
                return 0
            fi
        fi
        [ "$timeout" = 1 ] && timeout=2
    done
    return 1
}

version_status() {
    local i
    local -a installed latest
    [[ "$ST_VERSION" =~ $VERSION_PATTERN ]] || { printf unknown_ver; return; }
    [ -n "$TAG" ] || return 0
    IFS=. read -r -a installed <<< "${ST_VERSION#v}"
    IFS=. read -r -a latest <<< "${TAG#v}"
    for i in 0 1 2; do
        if ((10#${installed[i]} < 10#${latest[i]})); then printf update; return; fi
        if ((10#${installed[i]} > 10#${latest[i]})); then printf newer; return; fi
    done
    printf current
}

# 下載 $1 存成 $2；HTTP 錯誤（例如 404）時用 $3 當訊息結束，斷線或逾時說下載失敗
fetch() {
    local http
    http=$(curl -fsSL --connect-timeout 10 --retry 2 -o "$2" -w '%{http_code}' "$1" 2>/dev/null) && return 0
    # 僅 ZIP 的 404 代表該平台缺包，連線錯誤不能當成缺包。
    if [[ "$http" = 404 && "$2" = *.zip ]]; then warn "$3" >&2; exit 22; fi
    [ "$http" = 404 ] && die "$3"
    die "$(t download_fail)"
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
        rc=$?
    done
    if [ "$rc" != 0 ]; then
        printf '%s\n' "$err" >&2
        if [ "$rc" = 22 ] && [ "$NO_MENU" = 0 ] && [ -z "$LANG_ARG" ]; then exit 22; fi
        exit 1
    fi
    ok "$(t sha_ok "$TAG")"
    PKG="$WORK/$zip"
}

# 安裝或更新：保留原本 config.cfg 的設定；$1 不是空字串時語言改成它
do_install() {
    local new_lang=$1 name dir app lib mod new tmp stage="$WORK/stage" games="" version installed=0
    assert_game_closed
    while IFS=$'\t' read -r name dir app <&3; do
        [ -n "$dir" ] || continue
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
    version=$(tr -d ' \r\n' < "$stage/defilade_zh/VERSION") || die "$(t bad_zip)"
    [ -n "$version" ] || die "$(t bad_zip)"
    while IFS=$'\t' read -r name dir app <&3; do
        [ -n "$dir" ] || continue
        # 舊版離線包沒有正式版載入器；自訂路徑只接受可辨識的試玩版目錄。
        case "$version" in
            *-dev) ;;  # 開發包沿用建置工具的預設版號，不代表舊版。
            v0.[012].*|v0.3.0)
                if [ "$name" != demo ] && { [ "$name" = full ] || [ "$TARGET" = full ] || [ "${dir##*/}" != "Defilade Demo" ]; }; then
                    warn "$(t demo_only "$version")"
                    continue
                fi ;;
        esac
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
        installed=1
    done 3<<EOF
$games
EOF
    [ "$installed" = 1 ] || exit 1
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
    menu_key 1; say "$(t follow "$(t "name_$AUTO_GAME")")"
    menu_key 2; say "$(t name_zh_TW)"
    menu_key 3; say "$(t simplified)"
    menu_key 4; say "$(t lang_en)"
    menu_key 0; say "$(t cancel)"
    while :; do
        ask "$(t enter_default "$DEFAULT_PICK")"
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
    local name dir app action choice row i count=0 selected=0 full=0 demo=0
    local lookup=1 missing=0 keys status color lang
    local -a choices
    while IFS= read -r row; do
        [ -n "$row" ] || continue
        count=$((count + 1))
        choices[count]=$row
        case "${row%%$'\t'*}" in full) ((full++)) ;; demo) ((demo++)) ;; esac
    done <<< "$GAMES"
    [ "$count" = 1 ] && selected=1
    [ -n "$ZIP_PATH" ] && lookup=0
    TAG=""
    while :; do
        [ -t 1 ] && [ "${TERM:-}" != dumb ] && printf '\033[H\033[2J'
        printf '%s%s%s\n' "$C_HEAD" "$(t title)" "$C_END"
        if [ "$lookup" = 1 ]; then say "$(t checking)"
        elif [ -n "$ZIP_PATH" ]; then say "$(t local_zip "$C_MUTED$ZIP_PATH$C_END")"
        elif [ -z "$TAG" ]; then warn "$(t latest_fail)"
        elif [ "$missing" = 1 ]; then warn "$(t no_mac_pkg "$TAG")"
        elif [ "$selected" = 0 ]; then say "$(t latest "$C_LATEST$TAG$C_END")"; fi
        if [ "$selected" = 0 ] && [ "$lookup" = 0 ]; then say ""; say "$(t pick_target)"; fi

        keys=""
        for ((i=1; i<=count; i++)); do
            [ "$selected" = 0 ] || [ "$selected" = "$i" ] || continue
            IFS=$'\t' read -r name dir app <<< "${choices[i]}"
            state "$dir" "$app"
            if [ "$selected" = 0 ]; then menu_key "$i"; keys+="$i "; fi
            printf '%s   ' "$(t "$name")"
            status=""
            if [ "$ST_INSTALLED" = 1 ]; then
                status=$(version_status)
                if [ -n "$status" ]; then
                    color=$C_WARN
                    [ "$status" = current ] && color=$C_OK
                    t installed "$color$ST_VERSION  $(t "$status")$C_END"
                else
                    t installed "$ST_VERSION"
                fi
                say ""
                if [ "$lookup" = 0 ]; then
                    lang=$(lang_name "$ST_LANG")
                    [ "$ST_LANG" = en ] || lang="$C_MUTED$(t patch_lang "$C_END$lang")"
                    say "    $lang"
                fi
            else
                say "$(t not_installed)"
            fi
            if [[ "$selected" != 0 || ( "$name" = full && "$full" -gt 1 ) || ( "$name" = demo && "$demo" -gt 1 ) ]]; then
                say "    $C_MUTED$dir$C_END"
            fi
            say ""
        done
        if [ "$lookup" = 1 ]; then
            lookup=0
            missing=0
            latest_tag menu
            continue
        fi
        if [[ -z "$ZIP_PATH" && ( -z "$TAG" || "$missing" = 1 ) ]]; then menu_key R; say "$(t retry)"; keys+="R "; fi
        if [ "$selected" != 0 ]; then
            GAMES=${choices[selected]}
            action=""
            if [ -n "$ZIP_PATH" ]; then
                if [ "$ST_INSTALLED" = 1 ]; then action=m_local_again; else action=m_local; fi
            elif [ -n "$TAG" ] && [ "$missing" = 0 ]; then
                case "$status" in
                    "") action=m_install ;;
                    update) action=m_update ;;
                    current) action=m_reinstall ;;
                    *) action=m_replace ;;
                esac
            fi
            if [ -n "$action" ]; then
                menu_key 1; say "$(t "$action" "$C_LATEST$TAG$C_END")"
                keys+="1 "
            fi
            if [ "$ST_INSTALLED" = 1 ]; then
                menu_key 2; say "$(t m_lang)"
                keys+="2 "
                menu_key 3; say "$C_ERR$(t m_uninstall)$C_END"
            else
                menu_key 3; say "$C_ERR$(t m_clean)$C_END"
            fi
            keys+="3 "
            say ""
            if [ "$name" = full ]; then
                if [ "$ST_INSTALLED" = 1 ] && [ "$ST_LANG" != en ]; then say "$(t disable_first)"; fi
                say "$(t native_cn)"
                say ""
            fi
        fi
        say "${C_MUTED}----------------------------------------$C_END"
        if [ "$selected" != 0 ] && [ "$count" -gt 1 ]; then menu_key T; say "$(t m_target)"; keys+="T "; fi
        menu_key L; t m_ui; printf '   '; menu_key Q; say "$(t m_quit)"
        keys+="L Q"
        while :; do
            ask "$(t prompt)"
            choice=$(printf '%s' "$ANSWER" | tr '[:lower:]' '[:upper:]')
            case " $keys " in *" $choice "*) break ;; esac
            warn "$(t valid_keys "$keys")"
        done
        case "$choice" in
            R) TAG=""; lookup=1; continue ;;
            Q) return ;;
            L)
                menu_key 1; printf '繁體中文   '; menu_key 2; printf '简体中文   '; menu_key 3; say "English"
                ask ">"
                case "$ANSWER" in 1) UI=tw ;; 2) UI=cn ;; 3) UI=en ;; esac
                continue
                ;;
        esac
        if [ "$selected" = 0 ]; then selected=$choice; continue; fi
        case "$choice" in
            T) selected=0; continue ;;
            1)
                PICKED=""
                if [ "$ST_INSTALLED" = 0 ]; then
                    select_game_lang
                    [ -n "$PICKED" ] || continue
                elif [[ -n "$ZIP_PATH" || "$status" = newer || "$status" = unknown_ver ]]; then
                    ask "$C_ERR$(t confirm_replace "$(t "$action" "$TAG")")$C_END"
                    case "$ANSWER" in y | Y) ;; *) continue ;; esac
                fi
                # 子行程裡執行：出錯時只結束這個動作，回到選單
                ( do_install "$PICKED" )
                [ "$?" = 22 ] && missing=1
                ;;
            2)
                select_game_lang
                [ -n "$PICKED" ] && ( set_game_lang "$PICKED" )
                ;;
            3)
                ask "$C_ERR$(t confirm_remove "$(t "$name")  $dir")$C_END"
                case "$ANSWER" in y | Y) ( do_uninstall ) ;; esac
                ;;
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
# Defilade_zh install.sh EOF
