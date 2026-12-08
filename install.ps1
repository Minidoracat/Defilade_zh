<#
.SYNOPSIS
    Defilade 繁簡中文化（Defilade_zh）Windows 一行安裝腳本。
.EXAMPLE
    irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1 | iex
.EXAMPLE
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1))) -Lang zh_TW
#>
[CmdletBinding()]
param(
    [ValidateSet("auto", "zh_TW", "zh_CN", "en")]
    [string]$Lang = "auto",
    [ValidateSet("All", "Demo", "Full")]
    [string]$Target = "All",
    [string]$GameDir = "",
    [string]$ZipPath = "",
    [string]$Repo = "Minidoracat/Defilade_zh"
)

$ErrorActionPreference = "Stop"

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

function Find-DefiladeDirs([string]$targetMode) {
    $appIds = switch ($targetMode) {
        "Demo" { @(5592220) }
        "Full" { @(5246700) }
        default { @(5246700, 5592220) }
    }
    $found = [System.Collections.Generic.List[hashtable]]::new()
    foreach ($lib in (Get-SteamLibraries)) {
        foreach ($id in $appIds) {
            $acf = Join-Path $lib "steamapps\appmanifest_$id.acf"
            if (-not (Test-Path $acf)) { continue }
            $raw = Get-Content -Path $acf -Raw -Encoding UTF8
            $m = [regex]::Match($raw, '"installdir"\s+"([^"]+)"')
            if (-not $m.Success) { continue }
            $dir = Join-Path $lib ("steamapps\common\" + $m.Groups[1].Value)
            if (Test-Path (Join-Path $dir "Defilade.exe")) {
                $label = if ($id -eq 5592220) { "Defilade Demo" } else { "Defilade" }
                $found.Add(@{ Name = $label; Path = $dir; AppId = $id })
            }
        }
    }
    return $found
}

function Test-IsOurHidDll([string]$dllPath) {
    if (-not (Test-Path $dllPath)) { return $true }
    $bytes = [System.IO.File]::ReadAllBytes($dllPath)
    $ascii = [System.Text.Encoding]::ASCII.GetString($bytes)
    return $ascii.Contains("defilade_zh_loader_version")
}

# 1. 檢查遊戲是否執行中
if (Get-Process -Name "Defilade" -ErrorAction SilentlyContinue) {
    throw "偵測到 Defilade 正在執行，請先關閉遊戲再執行安裝。"
}

# 2. 定位遊戲目錄
$targets = @()
if ($GameDir -ne "") {
    if (-not (Test-Path (Join-Path $GameDir "Defilade.exe"))) {
        throw "指定目錄內找不到 Defilade.exe：$GameDir"
    }
    $targets = @(@{ Name = "Defilade"; Path = (Resolve-Path $GameDir).Path; AppId = 0 })
} else {
    $targets = Find-DefiladeDirs $Target
    if ($targets.Count -eq 0) {
        throw "在 Steam 遊戲庫找不到 Defilade（Demo 5592220 或正式版 5246700）。請改用 -GameDir 指定路徑。"
    }
}

foreach ($t in $targets) {
    Write-Host "[✓] 找到 $($t.Name)（$($t.Path)）" -ForegroundColor Green
}

# 3. 取得發布 ZIP 並驗證 SHA-256
$tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("defilade_zh_inst_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmpDir -Force | Out-Null

try {
    $archive = $ZipPath
    if ($archive -eq "") {
        $headers = @{ "User-Agent" = "Defilade_zh-Installer" }
        $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers $headers
        $zipAsset = $rel.assets | Where-Object { $_.name -like "Defilade_zh-win64-*.zip" } | Select-Object -First 1
        $shaAsset = $rel.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" } | Select-Object -First 1
        if (-not $zipAsset -or -not $shaAsset) {
            throw "最新 Release（$($rel.tag_name)）缺少必要壓縮包或 SHA256SUMS.txt。"
        }
        $archive = Join-Path $tmpDir $zipAsset.name
        $shaFile = Join-Path $tmpDir "SHA256SUMS.txt"
        Write-Host "[…] 下載 $($zipAsset.name)..." -ForegroundColor Cyan
        Invoke-WebRequest -Uri $zipAsset.browser_download_url -OutFile $archive -Headers $headers
        Invoke-WebRequest -Uri $shaAsset.browser_download_url -OutFile $shaFile -Headers $headers

        $expected = $null
        foreach ($line in (Get-Content -Path $shaFile -Encoding UTF8)) {
            if ($line -match '^\s*([0-9a-fA-F]{64})\s+\*?(.+)$') {
                if ($Matches[2].Trim() -eq $zipAsset.name) {
                    $expected = $Matches[1].ToLowerInvariant()
                    break
                }
            }
        }
        if (-not $expected) { throw "SHA256SUMS.txt 找不到 $($zipAsset.name) 的雜湊值。" }
        $actual = (Get-FileHash -Path $archive -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $expected) {
            throw "SHA-256 驗證失敗！預期 $expected，實際 $actual。"
        }
        Write-Host "[✓] 下載完成，SHA-256 驗證通過（$($rel.tag_name)）" -ForegroundColor Green
    }

    # 4. 解壓並安裝到各目標目錄（零改動任何原版檔案）
    $stage = Join-Path $tmpDir "stage"
    Expand-Archive -Path $archive -DestinationPath $stage -Force
    if (-not (Test-Path (Join-Path $stage "hid.dll")) -or -not (Test-Path (Join-Path $stage "defilade_zh\bootstrap.gd"))) {
        throw "壓縮包結構異常，缺少 hid.dll 或 defilade_zh\bootstrap.gd。"
    }

    foreach ($t in $targets) {
        $dst = $t.Path
        $existingDll = Join-Path $dst "hid.dll"
        if (-not (Test-IsOurHidDll $existingDll)) {
            throw "遊戲目錄已存在其他來源的 hid.dll（$existingDll），為免覆蓋已中止安裝。"
        }
        Copy-Item -Path (Join-Path $stage "hid.dll") -Destination $existingDll -Force
        $dstMod = Join-Path $dst "defilade_zh"
        if (Test-Path $dstMod) { Remove-Item -Path $dstMod -Recurse -Force }
        Copy-Item -Path (Join-Path $stage "defilade_zh") -Destination $dstMod -Recurse -Force

        # 若使用者指定了 -Lang，寫入 config.cfg
        if ($Lang -ne "auto") {
            $cfgPath = Join-Path $dstMod "config.cfg"
            if (Test-Path $cfgPath) {
                $cfg = Get-Content -Path $cfgPath -Raw -Encoding UTF8
                $cfg = [regex]::Replace($cfg, '(?m)^lang\s*=.*$', "lang = `"$Lang`"")
                [System.IO.File]::WriteAllText($cfgPath, $cfg, [System.Text.UTF8Encoding]::new($false))
            }
        }
        Write-Host "[✓] 已安裝至 $($t.Path)（語系：$Lang；未修改任何遊戲原檔）" -ForegroundColor Green
    }
    Write-Host ""
    Write-Host "完成！直接從 Steam 啟動遊戲即可。" -ForegroundColor Yellow
} finally {
    if (Test-Path $tmpDir) { Remove-Item -Path $tmpDir -Recurse -Force -ErrorAction SilentlyContinue }
}
