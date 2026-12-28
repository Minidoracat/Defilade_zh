<#
.SYNOPSIS
    Defilade 繁簡中文化（Defilade_zh）Windows 安裝工具：安裝、更新、切換遊戲語言、移除，全部用同一個指令。
.EXAMPLE
    irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1 | iex
.EXAMPLE
    # 不顯示選單，直接安裝或更新（省略 -Lang 時保留原本的語言設定）
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1))) -NoMenu -Lang zh_TW
#>
[CmdletBinding()]
param(
    [ValidateSet("", "auto", "zh_TW", "zh_CN", "en")]
    [string]$Lang = "",
    [switch]$NoMenu,
    [switch]$Uninstall,
    # 只剩正式版，-Target 已無作用；仍接受 All／Full，已公開的「-Target Full」指令才不會報錯（試玩版已下架）
    [ValidateSet("All", "Full")]
    [string]$Target = "All",
    [string]$GameDir = "",
    [string]$ZipPath = "",
    [string]$Repo = "Minidoracat/Defilade_zh"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # Windows PowerShell 5.1 顯示下載進度條會讓下載慢上數十倍
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Texts = @{
    title            = @{ tw = "Defilade 中文化安裝工具"; cn = "Defilade 汉化安装工具"; en = "Defilade Chinese localization installer" }
    Full             = @{ tw = "正式版"; cn = "正式版"; en = "Full game" }
    Custom           = @{ tw = "指定目錄"; cn = "指定目录"; en = "Selected folder" }
    pick_target      = @{ tw = "要管理哪個遊戲版本？"; cn = "请选择游戏版本："; en = "Which game do you want to manage?" }
    m_target         = @{ tw = "重選遊戲版本"; cn = "重新选择游戏版本"; en = "Choose another game" }
    disable_first    = @{ tw = "改用官方簡中：先選 [2] 再選 [4] 停用補丁，然後重開遊戲。"; cn = "改用官方简中：先选 [2] 再选 [4] 停用补丁，然后重启游戏。"; en = "For official Simplified Chinese, disable the patch with [2] then [4] and restart." }
    native_cn        = @{ tw = "正式版內建簡中，免裝補丁。在 Options > Language 選「简体中文」。"; cn = '正式版自带简体中文，无需安装补丁。在 Options > Language 选择“简体中文”。'; en = "Select 简体中文 in Options > Language. No patch needed." }
    not_installed    = @{ tw = "尚未安裝中文化"; cn = "尚未安装汉化补丁"; en = "Not installed" }
    installed        = @{ tw = "已安裝 {0}"; cn = "已安装 {0}"; en = "Installed {0}" }
    patch_lang       = @{ tw = "補丁語言：{0}"; cn = "补丁语言：{0}"; en = "Patch language: {0}" }
    unknown_ver      = @{ tw = "版本不明"; cn = "版本未知"; en = "Unknown version" }
    checking         = @{ tw = "正在查詢補丁最新版…"; cn = "正在查询补丁最新版…"; en = "Checking for the latest patch…" }
    latest           = @{ tw = "補丁最新版：{0}"; cn = "补丁最新版：{0}"; en = "Latest patch: {0}" }
    latest_fail      = @{ tw = "無法查詢補丁最新版。"; cn = "无法查询补丁最新版。"; en = "Could not check for the latest patch." }
    retry            = @{ tw = "重新查詢"; cn = "重新查询"; en = "Check again" }
    update           = @{ tw = "有新版"; cn = "有新版"; en = "New version available" }
    current          = @{ tw = "已是最新版"; cn = "已是最新版"; en = "Up to date" }
    newer            = @{ tw = "本機版本較新"; cn = "本地版本较新"; en = "Local version is newer" }
    local_zip        = @{ tw = "安裝來源：{0}"; cn = "安装来源：{0}"; en = "Install source: {0}" }
    m_local          = @{ tw = "使用本機檔案安裝中文化"; cn = "从本地安装包安装汉化补丁"; en = "Install from local package" }
    m_local_again    = @{ tw = "使用本機檔案重新安裝"; cn = "从本地安装包重新安装"; en = "Reinstall from local package" }
    m_install        = @{ tw = "安裝中文化 {0}"; cn = "安装汉化补丁 {0}"; en = "Install {0}" }
    m_update         = @{ tw = "更新到 {0}（保留設定）"; cn = "更新到 {0}（保留设置）"; en = "Update to {0} (keep settings)" }
    m_reinstall      = @{ tw = "重新安裝 {0}"; cn = "重新安装 {0}"; en = "Reinstall {0}" }
    m_replace        = @{ tw = "改裝 {0}"; cn = "改装为 {0}"; en = "Replace with {0}" }
    confirm_replace  = @{ tw = "可能會降版。{0}？輸入 y 確認，按 Enter 取消"; cn = "可能会降级。{0}？输入 y 确认，按 Enter 取消"; en = "This could downgrade the patch. {0}? Type y to confirm or press Enter to cancel" }
    m_lang           = @{ tw = "切換補丁語言或停用補丁"; cn = "切换补丁语言或停用补丁"; en = "Change patch language or disable the patch" }
    m_uninstall      = @{ tw = "移除中文化與設定"; cn = "卸载汉化补丁并删除设置"; en = "Uninstall and remove settings" }
    m_clean          = @{ tw = "清除殘留檔案與設定"; cn = "清理残留文件和设置"; en = "Clean up leftover files and settings" }
    m_ui             = @{ tw = "選單語言 / Menu language"; cn = "菜单语言 / Menu language"; en = "Menu language / 選單語言" }
    m_quit           = @{ tw = "離開"; cn = "退出"; en = "Quit" }
    prompt           = @{ tw = "輸入選項後按 Enter"; cn = "输入选项后按 Enter"; en = "Enter an option and press Enter" }
    valid_keys       = @{ tw = "可用按鍵：{0}"; cn = "可用按键：{0}"; en = "Available keys: {0}" }
    invalid          = @{ tw = "沒有這個選項。"; cn = "没有这个选项。"; en = "No such option." }
    press_enter      = @{ tw = "按 Enter 回到選單"; cn = "按 Enter 返回菜单"; en = "Press Enter to return to the menu" }
    running          = @{ tw = "Defilade 正在執行，請先關閉遊戲。"; cn = "Defilade 正在运行，请先关闭游戏。"; en = "Defilade is running. Close the game first." }
    not_found        = @{ tw = "在 Steam 遊戲庫找不到 Defilade 正式版。請用 -GameDir 指定遊戲資料夾（試玩版已下架、不再支援，要移除試玩版裡的中文化也用 -GameDir）。"; cn = "在 Steam 游戏库找不到 Defilade 正式版。请用 -GameDir 指定游戏文件夹（试玩版已下架、不再支持，要移除试玩版里的汉化也用 -GameDir）。"; en = "Defilade (full game) was not found in your Steam libraries. Use -GameDir to point to the game folder. The demo has been withdrawn and is no longer supported; to remove the patch from it, also use -GameDir." }
    bad_dir          = @{ tw = "指定的資料夾裡沒有 Defilade.exe：{0}"; cn = "指定的文件夹里没有 Defilade.exe：{0}"; en = "Defilade.exe not found in {0}" }
    pick_lang        = @{ tw = "要使用哪種補丁語言？"; cn = "请选择补丁语言："; en = "Which patch language do you want?" }
    lang_auto        = @{ tw = "自動（目前為{0}）"; cn = "自动（当前为{0}）"; en = "Automatic (currently {0})" }
    follow           = @{ tw = "跟隨系統（目前為{0}）"; cn = "跟随系统（当前为{0}）"; en = "Follow system language (currently {0})" }
    simplified       = @{ tw = "簡體中文（補丁譯文）"; cn = "简体中文（补丁译文）"; en = "Simplified Chinese (patch translation)" }
    lang_en          = @{ tw = "停用補丁，使用遊戲原本的語言"; cn = "停用补丁，使用游戏原本的语言"; en = "Disable the patch and use the game's own language" }
    enter_default    = @{ tw = "請輸入選項（按 Enter 選 [{0}]）"; cn = "请输入选项（按 Enter 选 [{0}]）"; en = "Choose an option (press Enter for [{0}])" }
    cancel           = @{ tw = "取消"; cn = "取消"; en = "Cancel" }
    downloading      = @{ tw = "下載 {0}..."; cn = "下载 {0}..."; en = "Downloading {0}..." }
    sha_ok           = @{ tw = "下載完成，SHA-256 驗證通過（{0}）"; cn = "下载完成，SHA-256 校验通过（{0}）"; en = "Downloaded and SHA-256 verified ({0})" }
    bad_release      = @{ tw = "最新版本（{0}）缺少安裝檔或 SHA256SUMS.txt。"; cn = "最新版本（{0}）缺少安装文件或 SHA256SUMS.txt。"; en = "Release {0} is missing the package or SHA256SUMS.txt." }
    sha_missing      = @{ tw = "SHA256SUMS.txt 裡找不到 {0} 的雜湊值。"; cn = "SHA256SUMS.txt 里找不到 {0} 的哈希值。"; en = "SHA256SUMS.txt has no hash for {0}." }
    sha_bad          = @{ tw = "SHA-256 驗證失敗！預期 {0}，實際 {1}。"; cn = "SHA-256 校验失败！预期 {0}，实际 {1}。"; en = "SHA-256 mismatch! Expected {0}, got {1}." }
    bad_zip          = @{ tw = "安裝檔內容不完整（缺少 hid.dll 或 defilade_zh\bootstrap.gd）。"; cn = "安装文件内容不完整（缺少 hid.dll 或 defilade_zh\bootstrap.gd）。"; en = "The package is incomplete (missing hid.dll or defilade_zh\bootstrap.gd)." }
    foreign_hid      = @{ tw = "{0} 是其他模組的 hid.dll，為了不覆蓋它，已停止安裝。"; cn = "{0} 是其他模组的 hid.dll，为了不覆盖它，已停止安装。"; en = "{0} belongs to another mod; installation stopped so it is not overwritten." }
    installed_to     = @{ tw = "已安裝到 {0}（補丁語言：{1}；沒有修改任何遊戲原檔）"; cn = "已安装到 {0}（补丁语言：{1}；没有修改任何游戏原文件）"; en = "Installed to {0} (patch language: {1}; no game files were modified)" }
    done_install     = @{ tw = "完成！直接從 Steam 啟動遊戲即可。之後要更新，再執行同一個指令。"; cn = "完成！直接从 Steam 启动游戏即可。之后要更新，再运行同一个命令。"; en = "Done! Start the game from Steam. Run the same command again to update." }
    sac_on           = @{ tw = "這台電腦開著「智慧型應用程式控制」，可能會擋下中文化，讓遊戲打不開。遇到時請先用安裝指令的選單移除中文化，遊戲就能照常玩；怎麼確認原因請看 {0} 。不建議為了中文化關掉它。"; cn = '这台电脑开着“智能应用控制”，可能会拦截汉化补丁，让游戏打不开。遇到时请先用安装命令的菜单卸载汉化补丁，游戏就能照常玩；怎么确认原因请看 {0} 。不建议为了汉化关掉它。'; en = "Smart App Control is on for this PC and may block the patch, which stops the game from starting. If that happens, uninstall the patch from this installer's menu and the game will run as usual. How to check the cause: {0} . We do not recommend turning it off for this patch." }
    lang_set         = @{ tw = "下次啟動遊戲時生效：{0}"; cn = "下次启动游戏时生效：{0}"; en = "Next time you start the game: {0}" }
    confirm_remove   = @{ tw = "只移除 {0} 的中文化與補丁設定？輸入 y 移除，按 Enter 取消"; cn = "仅移除 {0} 的汉化和补丁设置？输入 y 移除，按 Enter 取消"; en = "Remove the patch and its settings from {0} only? Type y to remove or press Enter to cancel" }
    removed          = @{ tw = "已從 {0} 移除中文化，遊戲恢復原版。"; cn = "已从 {0} 移除汉化，游戏恢复原版。"; en = "Removed from {0}; the game is back to the original." }
    nothing_removed  = @{ tw = "{0} 沒有中文化的檔案，不需要移除。"; cn = "{0} 没有汉化的文件，不需要移除。"; en = "No localization files in {0}; nothing to remove." }
    skip_foreign     = @{ tw = "略過 {0}（不是本模組的檔案）"; cn = "跳过 {0}（不是本模组的文件）"; en = "Skipped {0} (not ours)" }
    error            = @{ tw = "發生錯誤：{0}"; cn = "发生错误：{0}"; en = "Error: {0}" }
}

$LangNames = @{
    zh_TW = @{ tw = "繁體中文"; cn = "繁体中文"; en = "Traditional Chinese" }
    zh_CN = @{ tw = "簡體中文"; cn = "简体中文"; en = "Simplified Chinese" }
    en    = @{ tw = "補丁已停用，使用遊戲原本的語言"; cn = "补丁已停用，使用游戏原本的语言"; en = "Patch disabled, using the game's own language" }
}

function Get-ZhKind([string]$culture) {
    if ($culture -match '^zh-(CN|SG)$' -or $culture -match 'Hans') { return "cn" }
    if ($culture -like "zh*") { return "tw" }
    return "en"
}
# 遊戲設成 auto 時看 Windows 顯示語言（Godot 的 OS.get_locale 讀 GetUserDefaultUILanguage），不是中文就用繁中。
# 先讀使用者設定的顯示語言：Windows PowerShell 5.1 在 UTF-8 等主控台字碼頁下，Get-UICulture 會把中文濾掉、回報 en-US
$DisplayLang = @((Get-ItemProperty "HKCU:\Control Panel\Desktop" -Name PreferredUILanguages -ErrorAction SilentlyContinue).PreferredUILanguages)[0]
if (-not $DisplayLang) { $DisplayLang = (Get-UICulture).Name }
$UiKind = Get-ZhKind $DisplayLang
$AutoGame = if ($UiKind -eq "cn") { "zh_CN" } else { "zh_TW" }
# 選單語言：顯示語言是英文、地區格式是中文的人（常見於英文版 Windows）也給中文選單
$SysKind = if ($UiKind -ne "en") { $UiKind } else { Get-ZhKind (Get-Culture).Name }
# 這種人若在中國地區，auto 會選到繁中，所以預設改選簡中
$DefaultPick = if ($SysKind -eq "cn" -and $AutoGame -ne "zh_CN") { "3" } else { "1" }
# 存在雜湊表裡讓函式能改：用 & ([scriptblock]::Create(...)) 執行時 $script: 指向呼叫端，不是這份腳本
$Menu = @{ Ui = $SysKind }
$InteractiveOutput = -not [Console]::IsOutputRedirected -and $env:TERM -ne "dumb"

function Write-Tint([string]$text, [string]$color, [switch]$NoNewline) {
    if ($InteractiveOutput -and -not $env:NO_COLOR) {
        Write-Host $text -ForegroundColor $color -NoNewline:$NoNewline
    } else {
        Write-Host $text -NoNewline:$NoNewline
    }
}

function Write-MenuKey([string]$key) {
    Write-Tint "[$key] " Cyan -NoNewline
}

# 只拆譯文中的欄位，不在組合後的文字裡搜尋版號或路徑。
function Write-MenuField([string]$key, [string]$value, [string]$color) {
    $before, $after = (T $key) -split '\{0\}', 2
    Write-Host $before -NoNewline
    Write-Tint $value $color -NoNewline
    Write-Host $after
}

function T([string]$key) {
    $s = $Texts[$key][$Menu.Ui]
    if ($args.Count -gt 0) { return [string]::Format($s, $args) }
    return $s
}

function Get-LangName([string]$code) {
    if ($code -eq "auto") {
        return (T "lang_auto" $LangNames[$AutoGame][$Menu.Ui])
    }
    if ($LangNames.ContainsKey($code)) { return $LangNames[$code][$Menu.Ui] }
    return $code
}

function Get-SteamLibraries {
    $reg = Get-ItemProperty -Path "HKCU:\Software\Valve\Steam" -ErrorAction SilentlyContinue
    if (-not $reg -or -not $reg.SteamPath) { return @() }
    $steamRoot = $reg.SteamPath.Replace("/", "\")
    $libs = [System.Collections.Generic.List[string]]::new()
    $libs.Add($steamRoot)
    $vdf = Join-Path $steamRoot "steamapps\libraryfolders.vdf"
    if (Test-Path $vdf) {
        $text = [string](Get-Content -LiteralPath $vdf -Raw -Encoding UTF8 -ErrorAction SilentlyContinue)
        $inventory.Complete = $text -match '"path"\s+"[^"]+"'
        foreach ($m in [regex]::Matches($text, '"path"\s+"([^"]+)"')) {
            $p = $m.Groups[1].Value.Replace("\\", "\")
            if ($libs -notcontains $p) { $libs.Add($p) }
        }
    }
    return $libs
}

function Find-GameDirs {
    if ($GameDir -ne "") {
        if (-not (Test-Path (Join-Path $GameDir "Defilade.exe"))) { throw (T "bad_dir" $GameDir) }
        return @{ Edition = "Custom"; Path = (Resolve-Path -LiteralPath $GameDir).Path }
    }
    foreach ($lib in @(Get-SteamLibraries)) {
        $steamApps = [IO.Path]::Combine($lib, "steamapps")
        if (-not (Test-Path -LiteralPath $steamApps)) { $inventory.Complete = $false; continue }
        $acf = Join-Path $steamApps "appmanifest_5246700.acf"
        if (-not (Test-Path -LiteralPath $acf)) { continue }
        $text = Get-Content -LiteralPath $acf -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
        if (-not $text -or $text -notmatch '"installdir"\s+"([^"]+)"') { $inventory.Complete = $false; continue }
        $dir = Join-Path $steamApps ("common\" + $Matches[1])
        if (-not (Test-Path -LiteralPath (Join-Path $dir "Defilade.exe"))) { $inventory.Complete = $false; continue }
        @{ Edition = "Full"; Path = $dir }
    }
}

function Test-OurHidDll([string]$dllPath) {
    if (-not (Test-Path $dllPath)) { return $false }
    return [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($dllPath)).Contains("defilade_zh_loader_version")
}

function Read-Config([string]$cfgPath) {
    $values = [ordered]@{}
    if (Test-Path $cfgPath) {
        foreach ($line in (Get-Content -Path $cfgPath -Encoding UTF8)) {
            if ($line -match '^\s*([A-Za-z_]+)\s*=\s*(.*?)\s*$') { $values[$Matches[1]] = $Matches[2] }
        }
    }
    return $values
}

function Set-ConfigValues([string]$cfgPath, $values) {
    $cfg = Get-Content -Path $cfgPath -Raw -Encoding UTF8
    foreach ($k in $values.Keys) {
        # 只換那一行，不吃到前一個空行或 CRLF 的 \r
        $cfg = [regex]::Replace($cfg, "(?m)^[ \t]*$k[ \t]*=[^\r\n]*", "$k = $($values[$k])")
    }
    [System.IO.File]::WriteAllText($cfgPath, $cfg, [System.Text.UTF8Encoding]::new($false))
}

function Get-InstallState($game) {
    $mod = Join-Path $game.Path "defilade_zh"
    $state = @{ Installed = (Test-OurHidDll (Join-Path $game.Path "hid.dll")) -and (Test-Path (Join-Path $mod "bootstrap.gd")); Version = ""; Lang = "auto" }
    if ($state.Installed) {
        $verFile = Join-Path $mod "VERSION"
        if (Test-Path $verFile) { $state.Version = ([string](Get-Content -LiteralPath $verFile -Raw)).Trim() }
        $cfg = Read-Config (Join-Path $mod "config.cfg")
        if ($cfg.Contains("lang")) { $state.Lang = $cfg["lang"].Trim('"') }
    }
    return $state
}

# Windows 11 的智慧型應用程式控制（0 關閉、1 開啟、2 評估），只有「開啟」會擋檔案。只讀；讀不到就當作沒開，不能影響安裝
function Test-SmartAppControlOn {
    try {
        $policy = Get-ItemProperty -LiteralPath "HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy" -Name VerifiedAndReputablePolicyState -ErrorAction Stop
        return $policy.VerifiedAndReputablePolicyState -eq 1
    } catch { return $false }
}

function Assert-GameClosed {
    if (Get-Process -Name "Defilade" -ErrorAction SilentlyContinue) { throw (T "running") }
}

# 鏡像（mirror/_worker.js）送出這份腳本時，把下一行換成它自己的網址：只有用鏡像指令的人（中國大陸連不上 GitHub）先走鏡像，
# 鏡像失敗再退回 GitHub。從 GitHub 下載的這份是空的，只連 GitHub
$Mirror = ""

function Get-GitHubRelease([int]$timeout = 0, [string]$ref = "latest") {
    $headers = @{ "User-Agent" = "Defilade_zh-Installer" }
    return Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/$ref" -Headers $headers -TimeoutSec $timeout
}

function Get-LatestRelease([switch]$Interactive) {
    # 選單首輪共用 3 秒；非互動安裝沿用原本的逾時。
    $timeout = if ($Interactive) { 3 } else { 0 }
    if ($Mirror -and $Repo -eq "Minidoracat/Defilade_zh") {
        try {
            # 鏡像的 /releases/latest 轉址到 /releases/tag/<tag>：不跟轉址，從 Location 讀 tag
            $req = [Net.HttpWebRequest]::Create("$Mirror/releases/latest")
            $req.Method = "HEAD"; $req.AllowAutoRedirect = $false; $req.UserAgent = "Defilade_zh-Installer"
            $req.Timeout = 15000
            if ($Interactive) { $req.Timeout = 1000; $timeout = 2 }
            $resp = $req.GetResponse()
            $loc = $resp.Headers["Location"]
            $resp.Close()
            if ($loc -match '/releases/tag/(v\d+\.\d+\.\d+)$') {
                $tag = $Matches[1]
                # 和 GitHub API 的 release 同一個形狀，Save-Package 不必分來源
                $assets = "Defilade_zh-win64-$tag.zip", "SHA256SUMS.txt" | ForEach-Object { @{ name = $_; browser_download_url = "$Mirror/releases/download/$tag/$_" } }
                return @{ tag_name = $tag; assets = @($assets); mirror = $true }
            }
        } catch { }
    }
    return Get-GitHubRelease $timeout
}

function Get-Package($release, [string]$tmpDir) {
    if ($ZipPath -ne "") { return (Resolve-Path $ZipPath).Path }
    try { return Save-Package $release $tmpDir }
    catch {
        if (-not $release.mirror) { throw }
        # 鏡像下載或驗證失敗時，選單不能改裝玩家沒確認過的另一版。
        if ($NoMenu -or $Lang) { return Save-Package (Get-GitHubRelease) $tmpDir }
        $fallback = Get-GitHubRelease -ref "tags/$($release.tag_name)"
        $release.assets = $fallback.assets
        $release.mirror = $false
        return Save-Package $release $tmpDir
    }
}

function Get-PackageFiles($release) {
    $zipAsset = $release.assets | Where-Object { $_.name -eq "Defilade_zh-win64-$($release.tag_name).zip" } | Select-Object -First 1
    $shaAsset = $release.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" } | Select-Object -First 1
    if ($zipAsset -and $shaAsset) { return $zipAsset, $shaAsset }
}

# 不用 Invoke-WebRequest：檔頭關掉了它的進度條，自己讀串流，在主控台畫一行進度（輸出被導向時不畫）
function Save-Url([string]$url, [string]$path, [switch]$Bar) {
    $draw = $Bar.IsPresent -and -not [Console]::IsOutputRedirected
    try {
        $req = [Net.HttpWebRequest]::Create($url)
        $req.UserAgent = "Defilade_zh-Installer"
        $resp = $req.GetResponse()
        $in = $resp.GetResponseStream()
        $out = [IO.File]::Create($path)
        try {
            $total = $resp.ContentLength
            $buf = New-Object byte[] 65536
            $done = 0L
            $clock = [Diagnostics.Stopwatch]::StartNew()
            $show = {
                if ($total -gt 0) {
                    $fill = [int][Math]::Floor(30 * $done / $total)
                    $line = ("    [{0}{1}] {2,3}%  {3:N1} / {4:N1} MB" -f ("#" * $fill), ("-" * (30 - $fill)), [int][Math]::Floor(100 * $done / $total), ($done / 1MB), ($total / 1MB))
                } else { $line = ("    {0:N1} MB" -f ($done / 1MB)) }
                Write-Host "`r$line" -NoNewline
            }
            while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
                $out.Write($buf, 0, $n)
                $done += $n
                if ($draw -and $clock.ElapsedMilliseconds -ge 100) { & $show; $clock.Restart() }
            }
            if ($draw) { & $show; Write-Host "" }
        } finally { $out.Dispose(); $in.Dispose(); $resp.Close() }
    } catch [Management.Automation.MethodInvocationException] {
        if ($draw -and $done) { Write-Host "" }
        throw $_.Exception.InnerException  # 錯誤訊息只留「(404) Not Found」這類原因
    }
}

function Save-Package($release, [string]$tmpDir) {
    $zipAsset, $shaAsset = Get-PackageFiles $release
    if (-not $zipAsset) { throw (T "bad_release" $release.tag_name) }
    $archive = Join-Path $tmpDir $zipAsset.name
    $shaFile = Join-Path $tmpDir "SHA256SUMS.txt"
    Write-Tint ("[…] " + (T "downloading" $zipAsset.name)) Cyan
    Save-Url $zipAsset.browser_download_url $archive -Bar
    Save-Url $shaAsset.browser_download_url $shaFile
    $expected = $null
    foreach ($line in (Get-Content -Path $shaFile -Encoding UTF8)) {
        if ($line -match '^\s*([0-9a-fA-F]{64})\s+\*?(.+)$' -and $Matches[2].Trim() -eq $zipAsset.name) {
            $expected = $Matches[1].ToLowerInvariant()
            break
        }
    }
    if (-not $expected) { throw (T "sha_missing" $zipAsset.name) }
    # 不用 Get-FileHash：它在 Windows PowerShell 5.1 是 Utility 模組的腳本函式，PSModulePath 帶著 PowerShell 7 的路徑時（從 pwsh 開的視窗）會找不到
    $fs = [System.IO.File]::OpenRead($archive)
    try { $actual = ([System.BitConverter]::ToString([System.Security.Cryptography.SHA256]::Create().ComputeHash($fs)) -replace '-', '').ToLowerInvariant() }
    finally { $fs.Dispose() }
    if ($actual -ne $expected) { throw (T "sha_bad" $expected $actual) }
    Write-Tint ("[✓] " + (T "sha_ok" $release.tag_name)) Green
    return $archive
}

## 安裝或更新：保留原本 config.cfg 的設定；$newLang 不是空字串時改成它
function Install-Localization($games, $release, [string]$newLang) {
    Assert-GameClosed
    $tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("defilade_zh_inst_" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $tmpDir -Force | Out-Null
    try {
        $archive = Get-Package $release $tmpDir
        $stage = Join-Path $tmpDir "stage"
        # 不用 Expand-Archive：Windows PowerShell 5.1 可能載到 PowerShell 7 的 Archive 模組，呼叫不存在的多載而失敗
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::ExtractToDirectory($archive, $stage)
        if (-not (Test-Path (Join-Path $stage "hid.dll")) -or -not (Test-Path (Join-Path $stage "defilade_zh\bootstrap.gd"))) { throw (T "bad_zip") }
        foreach ($g in $games) {
            $dll = Join-Path $g.Path "hid.dll"
            if ((Test-Path $dll) -and -not (Test-OurHidDll $dll)) { throw (T "foreign_hid" $dll) }
        }
        foreach ($g in $games) {
            $dstMod = Join-Path $g.Path "defilade_zh"
            $keep = Read-Config (Join-Path $dstMod "config.cfg")
            if ($newLang -ne "") { $keep["lang"] = "`"$newLang`"" }
            Copy-Item -Path (Join-Path $stage "hid.dll") -Destination (Join-Path $g.Path "hid.dll") -Force
            if (Test-Path $dstMod) { Remove-Item -Path $dstMod -Recurse -Force }
            Copy-Item -Path (Join-Path $stage "defilade_zh") -Destination $dstMod -Recurse -Force
            if ($keep.Count -gt 0) { Set-ConfigValues (Join-Path $dstMod "config.cfg") $keep }
            Write-Tint ("[✓] " + (T "installed_to" $g.Path (Get-LangName (Get-InstallState $g).Lang))) Green
        }
        Write-Host ""
        Write-Tint (T "done_install") Yellow
        if (Test-SmartAppControlOn) { Write-Tint ("[!] " + (T "sac_on" "https://github.com/Minidoracat/Defilade_zh#win11-sac")) Yellow }
    } finally {
        if (Test-Path $tmpDir) { Remove-Item -Path $tmpDir -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

function Set-GameLang($games, [string]$code) {
    Assert-GameClosed
    foreach ($g in $games) {
        if (-not (Get-InstallState $g).Installed) { continue }
        Set-ConfigValues (Join-Path $g.Path "defilade_zh\config.cfg") @{ lang = "`"$code`"" }
    }
    Write-Tint ("[✓] " + (T "lang_set" (Get-LangName $code))) Green
}

function Uninstall-Localization($games) {
    Assert-GameClosed
    foreach ($g in $games) {
        $dll = Join-Path $g.Path "hid.dll"
        $mod = Join-Path $g.Path "defilade_zh"
        $found = $false
        if ((Test-Path $dll) -and -not (Test-OurHidDll $dll)) {
            Write-Warning (T "skip_foreign" $dll)
        } elseif (Test-Path $dll) {
            Remove-Item -Path $dll -Force
            $found = $true
        }
        if (Test-Path $mod) { Remove-Item -Path $mod -Recurse -Force; $found = $true }
        if ($found) { Write-Tint ("[✓] " + (T "removed" $g.Path)) Green }
        else { Write-Host (T "nothing_removed" $g.Path) }
    }
    # 快取與略過更新紀錄共用；指定目錄或有離線遊戲庫時，無法確認這是最後一份。
    if (-not $inventory.Complete) { return }
    foreach ($g in $inventory.Games) {
        if (Test-Path -LiteralPath (Join-Path $g.Path "defilade_zh")) { return }
    }
    $cache = Join-Path $env:APPDATA "Godot\app_userdata\Defilade\defilade_zh"
    if (Test-Path $cache) { Remove-Item -Path $cache -Recurse -Force }
}

function Read-Choice([string]$text) {
    $answer = Read-Host $text
    # 輸入被關閉（例如用管線餵答案）時停下，不要在選單裡無限循環
    if ($null -eq $answer) { throw "input closed" }
    return $answer.Trim()
}

## 選遊戲語言；回傳 zh_TW／zh_CN／auto／en，取消時回傳空字串
function Select-GameLang {
    Write-Host ""
    Write-Tint (T "pick_lang") Cyan
    Write-MenuKey 1; Write-Host (T "follow" (Get-LangName $AutoGame))
    Write-MenuKey 2; Write-Host (Get-LangName "zh_TW")
    Write-MenuKey 3; Write-Host (T "simplified")
    Write-MenuKey 4; Write-Host (T "lang_en")
    Write-MenuKey 0; Write-Host (T "cancel")
    while ($true) {
        $c = Read-Choice (T "enter_default" $DefaultPick)
        if ($c -eq "") { $c = $DefaultPick }
        switch ($c) {
            "1" { return "auto" }
            "2" { return "zh_TW" }
            "3" { return "zh_CN" }
            "4" { return "en" }
            "0" { return "" }
        }
        Write-Tint (T "invalid") Yellow
    }
}

$VersionPattern = '^v[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}\z'

function Get-VersionStatus($state, $release) {
    if (-not $state.Installed) { return "" }
    if ($state.Version -cnotmatch $VersionPattern) { return "unknown_ver" }
    if (-not $release) { return "" }
    $localVersion = [version]$state.Version.Substring(1)
    $latest = [version]$release.tag_name.Substring(1)
    if ($localVersion -lt $latest) { return "update" }
    if ($localVersion -gt $latest) { return "newer" }
    return "current"
}

function Show-Menu($games) {
    $game = if ($games.Count -eq 1) { $games[0] }
    $lookup = $ZipPath -eq ""
    $release = $null
    $missing = $false
    :menu while ($true) {
        if ($InteractiveOutput) { Clear-Host }
        Write-Tint (T "title") Cyan
        if ($lookup) { Write-Host (T "checking") }
        elseif ($ZipPath) { Write-MenuField "local_zip" $ZipPath DarkGray }
        elseif (-not $release) { Write-Tint (T "latest_fail") Yellow }
        elseif ($missing) { Write-Tint (T "bad_release" $release.tag_name) Yellow }
        elseif (-not $game) { Write-MenuField "latest" $release.tag_name Cyan }
        if (-not $game -and -not $lookup) { Write-Host ("`n" + (T "pick_target")) }

        $visible = if ($game) { $game } else { $games }
        $keys = @()
        foreach ($g in $visible) {
            if (-not $game) {
                $keys += [string]($keys.Count + 1)
                Write-MenuKey $keys.Count
            }
            Write-Host ((T $g.Edition) + "   ") -NoNewline
            $state = Get-InstallState $g
            $status = Get-VersionStatus $state $release
            if ($status) {
                $color = if ($status -eq "current") { "Green" } else { "Yellow" }
                Write-MenuField "installed" ($state.Version + "  " + (T $status)) $color
            } elseif ($state.Installed) { Write-Host (T "installed" $state.Version) }
            else { Write-Host (T "not_installed") }
            if ($state.Installed -and -not $lookup) {
                Write-Host "    " -NoNewline
                if ($state.Lang -ne "en") { Write-Tint (T "patch_lang" "") DarkGray -NoNewline }
                Write-Host (Get-LangName $state.Lang)
            }
            Write-Tint ("    " + $g.Path) DarkGray
            Write-Host ""
        }
        if ($lookup) {
            $lookup = $false
            try { $release = Get-LatestRelease -Interactive }
            catch { $release = $null }
            if ($release.tag_name -cnotmatch $VersionPattern) { $release = $null }
            $missing = $release -and -not (Get-PackageFiles $release)
            continue
        }

        if (-not $ZipPath -and (-not $release -or $missing)) {
            Write-MenuKey R; Write-Host (T "retry")
            $keys += "R"
        }
        if ($game) {
            $action = if ($ZipPath) {
                if ($state.Installed) { "m_local_again" } else { "m_local" }
            } elseif ($release -and -not $missing) {
                if (-not $state.Installed) { "m_install" }
                elseif ($status -eq "update") { "m_update" }
                elseif ($status -eq "current") { "m_reinstall" }
                else { "m_replace" }
            }
            if ($action) {
                Write-MenuKey 1
                if ($ZipPath) { Write-Host (T $action) }
                else { Write-MenuField $action $release.tag_name Cyan }
                $keys += "1"
            }
            if ($state.Installed) { Write-MenuKey 2; Write-Host (T "m_lang"); $keys += "2" }
            $remove = if ($state.Installed) { T "m_uninstall" } else { T "m_clean" }
            Write-MenuKey 3; Write-Tint $remove Red
            $keys += "3"
            Write-Host ""
            if ($game.Edition -eq "Full") {
                if ($state.Installed -and $state.Lang -ne "en") { Write-Host (T "disable_first") }
                Write-Host (T "native_cn")
                Write-Host ""
            }
        }
        Write-Tint "----------------------------------------" DarkGray
        if ($game -and $games.Count -gt 1) { Write-MenuKey T; Write-Host (T "m_target"); $keys += "T" }
        Write-MenuKey L; Write-Host ((T "m_ui") + "   ") -NoNewline
        Write-MenuKey Q; Write-Host (T "m_quit")
        $keys += "L", "Q"
        do {
            $choice = (Read-Choice (T "prompt")).ToUpperInvariant()
            if ($keys -contains $choice) { break }
            Write-Tint (T "valid_keys" ($keys -join ", ")) Yellow
        } while ($true)
        if ($choice -eq "R") { $release = $null; $lookup = $true; continue }
        if ($choice -eq "Q") { return }
        if ($choice -eq "L") {
            Write-MenuKey 1; Write-Host "繁體中文   " -NoNewline
            Write-MenuKey 2; Write-Host "简体中文   " -NoNewline
            Write-MenuKey 3; Write-Host "English"
            switch (Read-Choice ">") { "1" { $Menu.Ui = "tw" } "2" { $Menu.Ui = "cn" } "3" { $Menu.Ui = "en" } }
            continue
        }
        if (-not $game) { $game = $games[[int]$choice - 1]; continue }
        if ($choice -eq "T") { $game = $null; continue }
        try {
            switch ($choice) {
                "1" {
                    if ($state.Installed -and ($ZipPath -or $status -in "newer", "unknown_ver")) {
                        $label = if ($ZipPath) { T $action } else { T $action $release.tag_name }
                        Write-Tint (T "confirm_replace" $label) Red
                        if ((Read-Choice ">") -ne "y") { continue menu }
                    }
                    $newLang = ""
                    if (-not $state.Installed) {
                        $newLang = Select-GameLang
                        if (-not $newLang) { continue menu }
                    }
                    Install-Localization @($game) $release $newLang
                }
                "2" {
                    $code = Select-GameLang
                    if ($code -ne "") { Set-GameLang @($game) $code }
                }
                "3" {
                    Write-Tint (T "confirm_remove" ((T $game.Edition) + "  " + $game.Path)) Red
                    if ((Read-Choice ">") -eq "y") { Uninstall-Localization @($game) }
                }
            }
        } catch {
            if ($release) { $missing = -not (Get-PackageFiles $release) }
            Write-Tint ("[!] " + (T "error" $_.Exception.Message)) Red
        }
        Write-Host ""
        Read-Choice (T "press_enter") | Out-Null
    }
}

$inventory = @{ Complete = $false }
$inventory.Games = @(Find-GameDirs)
$games = @($inventory.Games)
if (-not $games.Count) { throw (T "not_found") }
if ($Uninstall) {
    Uninstall-Localization $games
} elseif ($NoMenu -or $Lang -ne "") {
    $release = $null
    if ($ZipPath -eq "") { $release = Get-LatestRelease }
    Install-Localization $games $release $Lang
} else {
    Show-Menu $games
}
# Defilade_zh install.ps1 EOF
