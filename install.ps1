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
    [ValidateSet("All", "Demo", "Full")]
    [string]$Target = "All",
    [string]$GameDir = "",
    [string]$ZipPath = "",
    [string]$Repo = "Minidoracat/Defilade_zh"
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # Windows PowerShell 5.1 顯示下載進度條會讓下載慢上數十倍
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Texts = @{
    title            = @{ tw = "Defilade 中文化（Defilade_zh）安裝工具"; cn = "Defilade 汉化（Defilade_zh）安装工具"; en = "Defilade Chinese localization (Defilade_zh) installer" }
    not_installed    = @{ tw = "尚未安裝中文化"; cn = "尚未安装汉化"; en = "Not installed" }
    installed        = @{ tw = "已安裝 {0}，遊戲語言：{1}"; cn = "已安装 {0}，游戏语言：{1}"; en = "Installed {0}, game language: {1}" }
    unknown_ver      = @{ tw = "（版本不明）"; cn = "（版本不明）"; en = "(unknown version)" }
    latest           = @{ tw = "最新版本：{0}"; cn = "最新版本：{0}"; en = "Latest version: {0}" }
    latest_fail      = @{ tw = "最新版本：查詢失敗（{0}）"; cn = "最新版本：查询失败（{0}）"; en = "Latest version: lookup failed ({0})" }
    local_zip        = @{ tw = "安裝來源：{0}"; cn = "安装来源：{0}"; en = "Install source: {0}" }
    m_install        = @{ tw = "安裝中文化"; cn = "安装汉化"; en = "Install" }
    m_update         = @{ tw = "更新到 {0}"; cn = "更新到 {0}"; en = "Update to {0}" }
    m_reinstall      = @{ tw = "重新安裝（已是最新版）"; cn = "重新安装（已是最新版）"; en = "Reinstall (already up to date)" }
    m_lang           = @{ tw = "切換遊戲語言"; cn = "切换游戏语言"; en = "Change game language" }
    m_uninstall      = @{ tw = "移除中文化"; cn = "移除汉化"; en = "Uninstall" }
    m_ui             = @{ tw = "選單語言 / Menu language"; cn = "菜单语言 / Menu language"; en = "Menu language / 選單語言" }
    m_quit           = @{ tw = "離開"; cn = "退出"; en = "Quit" }
    prompt           = @{ tw = "請輸入選項"; cn = "请输入选项"; en = "Choose an option" }
    invalid          = @{ tw = "沒有這個選項。"; cn = "没有这个选项。"; en = "No such option." }
    press_enter      = @{ tw = "按 Enter 回到選單"; cn = "按 Enter 返回菜单"; en = "Press Enter to return to the menu" }
    running          = @{ tw = "Defilade 正在執行，請先關閉遊戲。"; cn = "Defilade 正在运行，请先关闭游戏。"; en = "Defilade is running. Close the game first." }
    not_found        = @{ tw = "在 Steam 遊戲庫找不到 Defilade（試玩版或正式版）。請用 -GameDir 指定遊戲資料夾。"; cn = "在 Steam 游戏库找不到 Defilade（试玩版或正式版）。请用 -GameDir 指定游戏文件夹。"; en = "Defilade (demo or full game) was not found in your Steam libraries. Use -GameDir to point to the game folder." }
    bad_dir          = @{ tw = "指定的資料夾裡沒有 Defilade.exe：{0}"; cn = "指定的文件夹里没有 Defilade.exe：{0}"; en = "Defilade.exe not found in {0}" }
    pick_lang        = @{ tw = "遊戲要顯示哪種語言？"; cn = "游戏要显示哪种语言？"; en = "Which language should the game use?" }
    lang_auto        = @{ tw = "跟著 Windows 顯示語言自動選擇（目前是 {0}）"; cn = "跟随 Windows 显示语言自动选择（目前是 {0}）"; en = "Follow the Windows display language (currently {0})" }
    lang_en          = @{ tw = "英文（暫時關閉中文化）"; cn = "英文（暂时关闭汉化）"; en = "English (turn the localization off for now)" }
    enter_default    = @{ tw = "（直接按 Enter 選 [{0}]）"; cn = "（直接按 Enter 选 [{0}]）"; en = " (press Enter for [{0}])" }
    cancel           = @{ tw = "取消"; cn = "取消"; en = "Cancel" }
    downloading      = @{ tw = "下載 {0}..."; cn = "下载 {0}..."; en = "Downloading {0}..." }
    sha_ok           = @{ tw = "下載完成，SHA-256 驗證通過（{0}）"; cn = "下载完成，SHA-256 校验通过（{0}）"; en = "Downloaded and SHA-256 verified ({0})" }
    no_release       = @{ tw = "無法取得最新版本，請稍後再試：{0}"; cn = "无法获取最新版本，请稍后再试：{0}"; en = "Could not get the latest release, try again later: {0}" }
    bad_release      = @{ tw = "最新版本（{0}）缺少安裝檔或 SHA256SUMS.txt。"; cn = "最新版本（{0}）缺少安装文件或 SHA256SUMS.txt。"; en = "Release {0} is missing the package or SHA256SUMS.txt." }
    sha_missing      = @{ tw = "SHA256SUMS.txt 裡找不到 {0} 的雜湊值。"; cn = "SHA256SUMS.txt 里找不到 {0} 的哈希值。"; en = "SHA256SUMS.txt has no hash for {0}." }
    sha_bad          = @{ tw = "SHA-256 驗證失敗！預期 {0}，實際 {1}。"; cn = "SHA-256 校验失败！预期 {0}，实际 {1}。"; en = "SHA-256 mismatch! Expected {0}, got {1}." }
    bad_zip          = @{ tw = "安裝檔內容不完整（缺少 hid.dll 或 defilade_zh\bootstrap.gd）。"; cn = "安装文件内容不完整（缺少 hid.dll 或 defilade_zh\bootstrap.gd）。"; en = "The package is incomplete (missing hid.dll or defilade_zh\bootstrap.gd)." }
    foreign_hid      = @{ tw = "{0} 是其他模組的 hid.dll，為了不覆蓋它，已停止安裝。"; cn = "{0} 是其他模组的 hid.dll，为了不覆盖它，已停止安装。"; en = "{0} belongs to another mod; installation stopped so it is not overwritten." }
    installed_to     = @{ tw = "已安裝到 {0}（遊戲語言：{1}；沒有修改任何遊戲原檔）"; cn = "已安装到 {0}（游戏语言：{1}；没有修改任何游戏原文件）"; en = "Installed to {0} (game language: {1}; no game files were modified)" }
    done_install     = @{ tw = "完成！直接從 Steam 啟動遊戲即可。之後要更新，再執行同一個指令。"; cn = "完成！直接从 Steam 启动游戏即可。之后要更新，再运行同一个命令。"; en = "Done! Start the game from Steam. Run the same command again to update." }
    need_install     = @{ tw = "還沒有安裝中文化，請先選 [1] 安裝。"; cn = "还没有安装汉化，请先选 [1] 安装。"; en = "The localization is not installed yet. Choose [1] to install it first." }
    lang_set         = @{ tw = "已把遊戲語言改成 {0}，下次啟動遊戲生效。"; cn = "已把游戏语言改成 {0}，下次启动游戏生效。"; en = "Game language set to {0}. It takes effect the next time you start the game." }
    confirm_remove   = @{ tw = "確定要移除中文化嗎？輸入 y 確定"; cn = "确定要移除汉化吗？输入 y 确定"; en = "Remove the localization? Type y to confirm" }
    removed          = @{ tw = "已從 {0} 移除中文化，遊戲恢復原版。"; cn = "已从 {0} 移除汉化，游戏恢复原版。"; en = "Removed from {0}; the game is back to the original." }
    nothing_removed  = @{ tw = "{0} 沒有中文化的檔案，不需要移除。"; cn = "{0} 没有汉化的文件，不需要移除。"; en = "No localization files in {0}; nothing to remove." }
    skip_foreign     = @{ tw = "略過 {0}（不是本模組的檔案）"; cn = "跳过 {0}（不是本模组的文件）"; en = "Skipped {0} (not ours)" }
    error            = @{ tw = "發生錯誤：{0}"; cn = "发生错误：{0}"; en = "Error: {0}" }
}

$LangNames = @{
    zh_TW = @{ tw = "繁體中文"; cn = "繁体中文"; en = "Traditional Chinese" }
    zh_CN = @{ tw = "簡體中文"; cn = "简体中文"; en = "Simplified Chinese" }
    en    = @{ tw = "英文（中文化關閉）"; cn = "英文（汉化关闭）"; en = "English (localization off)" }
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
        $text = Get-Content -Path $vdf -Raw -Encoding UTF8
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
        return @(@{ Name = "Defilade"; Path = (Resolve-Path $GameDir).Path })
    }
    $appIds = switch ($Target) {
        "Demo" { @(5592220) }
        "Full" { @(5246700) }
        default { @(5246700, 5592220) }
    }
    $found = [System.Collections.Generic.List[hashtable]]::new()
    foreach ($lib in (Get-SteamLibraries)) {
        foreach ($id in $appIds) {
            $acf = Join-Path $lib "steamapps\appmanifest_$id.acf"
            if (-not (Test-Path $acf)) { continue }
            $m = [regex]::Match((Get-Content -Path $acf -Raw -Encoding UTF8), '"installdir"\s+"([^"]+)"')
            if (-not $m.Success) { continue }
            $dir = Join-Path $lib ("steamapps\common\" + $m.Groups[1].Value)
            if (Test-Path (Join-Path $dir "Defilade.exe")) {
                $name = if ($id -eq 5592220) { "Defilade Demo" } else { "Defilade" }
                $found.Add(@{ Name = $name; Path = $dir })
            }
        }
    }
    if ($found.Count -eq 0) { throw (T "not_found") }
    return $found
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
        if (Test-Path $verFile) { $state.Version = (Get-Content -Path $verFile -Raw).Trim() }
        $cfg = Read-Config (Join-Path $mod "config.cfg")
        if ($cfg.Contains("lang")) { $state.Lang = $cfg["lang"].Trim('"') }
    }
    return $state
}

function Assert-GameClosed {
    if (Get-Process -Name "Defilade" -ErrorAction SilentlyContinue) { throw (T "running") }
}

# 鏡像：作者的 Cloudflare 上只轉發這個 repo 的安裝腳本與 Releases（mirror/_worker.js），網址形狀和 github.com 相同。
# 先用鏡像、失敗再連 GitHub：GitHub 在中國大陸常連不上，而且多半要等到逾時才失敗。自訂網域在部分省份被擋（2026-12-10 福州聯通），所以 pages.dev 也列上
$Mirrors = "https://defilade.minidoracat.com", "https://defilade-zh.pages.dev"
$Agent = "Defilade_zh-Installer"

function Get-GitHubRelease {
    return Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ "User-Agent" = $Agent } -TimeoutSec 30
}

function Get-LatestRelease {
    if ($Repo -eq "Minidoracat/Defilade_zh") {
        foreach ($m in $Mirrors) {
            try {
                # /releases/latest 轉址到 /releases/tag/<tag>：不跟轉址，從 Location 讀 tag
                $req = [Net.HttpWebRequest]::Create("$m/releases/latest")
                $req.Method = "HEAD"; $req.AllowAutoRedirect = $false; $req.Timeout = 15000; $req.UserAgent = $Agent
                $resp = $req.GetResponse()
                $loc = $resp.Headers["Location"]
                $resp.Close()
                if ($loc -match '/releases/tag/(v\d+\.\d+\.\d+)$') {
                    $tag = $Matches[1]
                    # 和 GitHub API 的 release 同一個形狀，Save-Package 不必分來源
                    $assets = "Defilade_zh-win64-$tag.zip", "SHA256SUMS.txt" | ForEach-Object { @{ name = $_; url = "$m/releases/download/$tag/$_" } }
                    return @{ tag_name = $tag; assets = @($assets); mirror = $true }
                }
            } catch { }
        }
    }
    return Get-GitHubRelease
}

function Get-Package($release, [string]$tmpDir) {
    if ($ZipPath -ne "") { return (Resolve-Path $ZipPath).Path }
    try { return Save-Package $release $tmpDir }
    catch {
        if (-not $release.mirror) { throw }
        # 鏡像下載或驗證失敗：改從 GitHub 再來一次
        return Save-Package (Get-GitHubRelease) $tmpDir
    }
}

function Save-Package($release, [string]$tmpDir) {
    # GitHub 來的 asset url 是 api.github.com 的網址，要這個 Accept 才給檔案（轉到 release-assets）：不經過在中國大陸常連不上的 github.com
    $headers = @{ "User-Agent" = $Agent; "Accept" = "application/octet-stream" }
    $zipAsset = $release.assets | Where-Object { $_.name -eq "Defilade_zh-win64-$($release.tag_name).zip" } | Select-Object -First 1
    $shaAsset = $release.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" } | Select-Object -First 1
    if (-not $zipAsset -or -not $shaAsset) { throw (T "bad_release" $release.tag_name) }
    $archive = Join-Path $tmpDir $zipAsset.name
    $shaFile = Join-Path $tmpDir "SHA256SUMS.txt"
    Write-Host ("[…] " + (T "downloading" $zipAsset.name)) -ForegroundColor Cyan
    Invoke-WebRequest -UseBasicParsing -Uri $zipAsset.url -OutFile $archive -Headers $headers -TimeoutSec 30
    Invoke-WebRequest -UseBasicParsing -Uri $shaAsset.url -OutFile $shaFile -Headers $headers -TimeoutSec 30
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
    Write-Host ("[✓] " + (T "sha_ok" $release.tag_name)) -ForegroundColor Green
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
            Write-Host ("[✓] " + (T "installed_to" $g.Path (Get-LangName (Get-InstallState $g).Lang))) -ForegroundColor Green
        }
        Write-Host ""
        Write-Host (T "done_install") -ForegroundColor Yellow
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
    Write-Host ("[✓] " + (T "lang_set" (Get-LangName $code))) -ForegroundColor Green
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
        if ($found) { Write-Host ("[✓] " + (T "removed" $g.Path)) -ForegroundColor Green }
        else { Write-Host (T "nothing_removed" $g.Path) }
    }
    # 中文化在遊戲使用者資料夾留下的修補快取（遊戲本身的設定與存檔不動）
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
function Select-GameLang([bool]$allowCancel) {
    Write-Host ""
    Write-Host (T "pick_lang") -ForegroundColor Cyan
    Write-Host ("  [1] " + (Get-LangName "auto"))
    Write-Host ("  [2] " + $LangNames["zh_TW"][$Menu.Ui])
    Write-Host ("  [3] " + $LangNames["zh_CN"][$Menu.Ui])
    Write-Host ("  [4] " + (T "lang_en"))
    if ($allowCancel) { Write-Host ("  [0] " + (T "cancel")) }
    while ($true) {
        $c = Read-Choice ((T "prompt") + (T "enter_default" $DefaultPick))
        if ($c -eq "") { $c = $DefaultPick }
        switch ($c) {
            "1" { return "auto" }
            "2" { return "zh_TW" }
            "3" { return "zh_CN" }
            "4" { return "en" }
            "0" { if ($allowCancel) { return "" } }
        }
        Write-Host (T "invalid") -ForegroundColor Yellow
    }
}

function Show-Menu($games) {
    while ($true) {
        $release = $null
        $releaseErr = ""
        if ($ZipPath -eq "") {
            try { $release = Get-LatestRelease } catch { $releaseErr = $_.Exception.Message }
        }
        $states = @($games | ForEach-Object { Get-InstallState $_ })
        $anyInstalled = @($states | Where-Object { $_.Installed }).Count -gt 0
        $allLatest = $release -and @($states | Where-Object { $_.Version -ne $release.tag_name }).Count -eq 0

        Clear-Host
        Write-Host "============================================================" -ForegroundColor DarkCyan
        Write-Host ("  " + (T "title")) -ForegroundColor Cyan
        Write-Host "============================================================" -ForegroundColor DarkCyan
        for ($i = 0; $i -lt $games.Count; $i++) {
            Write-Host ("  " + $games[$i].Name + "  " + $games[$i].Path)
            $s = $states[$i]
            if ($s.Installed) {
                $ver = if ($s.Version) { $s.Version } else { T "unknown_ver" }
                Write-Host ("    " + (T "installed" $ver (Get-LangName $s.Lang))) -ForegroundColor Green
            } else {
                Write-Host ("    " + (T "not_installed")) -ForegroundColor Gray
            }
        }
        if ($ZipPath -ne "") { Write-Host ("  " + (T "local_zip" $ZipPath)) }
        elseif ($release) { Write-Host ("  " + (T "latest" $release.tag_name)) }
        else { Write-Host ("  " + (T "latest_fail" $releaseErr)) -ForegroundColor Yellow }
        Write-Host ""

        $installLabel = if (-not $anyInstalled) { T "m_install" } elseif ($allLatest) { T "m_reinstall" } elseif ($release) { T "m_update" $release.tag_name } else { T "m_install" }
        Write-Host ("  [1] " + $installLabel)
        # 沒偵測到完整安裝時也列出：裝到一半或手動刪過檔的人，要能用 [3] 清掉殘留
        Write-Host ("  [2] " + (T "m_lang"))
        Write-Host ("  [3] " + (T "m_uninstall"))
        Write-Host ("  [L] " + (T "m_ui"))
        Write-Host ("  [Q] " + (T "m_quit"))
        Write-Host ""

        $choice = (Read-Choice (T "prompt")).ToUpperInvariant()
        if ($choice -eq "Q") { return }
        if ($choice -eq "L") {
            Write-Host "  [1] 繁體中文   [2] 简体中文   [3] English"
            switch (Read-Choice ">") { "1" { $Menu.Ui = "tw" } "2" { $Menu.Ui = "cn" } "3" { $Menu.Ui = "en" } }
            continue
        }
        try {
            switch ($choice) {
                "1" {
                    if (-not $release -and $ZipPath -eq "") { throw (T "no_release" $releaseErr) }
                    $newLang = ""
                    if (-not $anyInstalled) { $newLang = Select-GameLang $false }
                    Install-Localization $games $release $newLang
                }
                "2" {
                    if (-not $anyInstalled) { Write-Host (T "need_install") -ForegroundColor Yellow }
                    else {
                        $code = Select-GameLang $true
                        if ($code -ne "") { Set-GameLang $games $code }
                    }
                }
                "3" {
                    if ((Read-Choice (T "confirm_remove")) -match '^[yY]') { Uninstall-Localization $games }
                }
                default { Write-Host (T "invalid") -ForegroundColor Yellow }
            }
        } catch {
            Write-Host ("[!] " + (T "error" $_.Exception.Message)) -ForegroundColor Red
        }
        Write-Host ""
        Read-Choice (T "press_enter") | Out-Null
    }
}

$games = @(Find-GameDirs)
if ($Uninstall) {
    Uninstall-Localization $games
} elseif ($NoMenu -or $Lang -ne "") {
    $release = $null
    if ($ZipPath -eq "") { $release = Get-LatestRelease }
    Install-Localization $games $release $Lang
} else {
    Show-Menu $games
}
