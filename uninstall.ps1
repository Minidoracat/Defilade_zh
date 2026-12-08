<#
.SYNOPSIS
    Defilade 繁簡中文化（Defilade_zh）Windows 一行移除腳本。
.EXAMPLE
    irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/uninstall.ps1 | iex
#>
[CmdletBinding()]
param(
    [string]$GameDir = ""
)

$ErrorActionPreference = "Stop"

if (Get-Process -Name "Defilade" -ErrorAction SilentlyContinue) {
    throw "偵測到 Defilade 正在執行，請先關閉遊戲再移除。"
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
    if ($GameDir -ne "") { return @((Resolve-Path $GameDir).Path) }
    $out = [System.Collections.Generic.List[string]]::new()
    foreach ($lib in (Get-SteamLibraries)) {
        foreach ($id in 5246700, 5592220) {
            $acf = Join-Path $lib "steamapps\appmanifest_$id.acf"
            if (-not (Test-Path $acf)) { continue }
            $raw = Get-Content -Path $acf -Raw -Encoding UTF8
            $m = [regex]::Match($raw, '"installdir"\s+"([^"]+)"')
            if ($m.Success) {
                $dir = Join-Path $lib ("steamapps\common\" + $m.Groups[1].Value)
                if (Test-Path $dir) { $out.Add($dir) }
            }
        }
    }
    return $out
}

function Test-IsOurHidDll([string]$dllPath) {
    if (-not (Test-Path $dllPath)) { return $false }
    $ascii = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($dllPath))
    return $ascii.Contains("defilade_zh_loader_version")
}

$dirs = Find-GameDirs
if ($dirs.Count -eq 0) {
    throw "找不到 Defilade 安裝目錄，請改用 -GameDir 指定路徑。"
}

foreach ($d in $dirs) {
    $removed = $false
    $dll = Join-Path $d "hid.dll"
    if (Test-Path $dll) {
        if (Test-IsOurHidDll $dll) {
            Remove-Item -Path $dll -Force
            $removed = $true
        } else {
            Write-Warning "略過 $dll（非本模組檔案）"
        }
    }
    $mod = Join-Path $d "defilade_zh"
    if (Test-Path $mod) {
        Remove-Item -Path $mod -Recurse -Force
        $removed = $true
    }
    if ($removed) {
        Write-Host "[✓] 已自 $d 移除 Defilade_zh，遊戲已恢復原版。" -ForegroundColor Green
    } else {
        Write-Host "[i] $d 未安裝 Defilade_zh。" -ForegroundColor Gray
    }
}
