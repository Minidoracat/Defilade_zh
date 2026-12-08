# 更新紀錄

本專案使用 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/) 格式。

## [Unreleased]

### 修正
- 征服模式的據點名（農場、戰壕、村莊）和據點相關戰報原本整串顯示英文。
- 無線電士兵喊的「Go」改譯「行動」（原本是「執行」）。
- 在 PowerShell 7 開出的 Windows PowerShell 視窗裡執行安裝指令時，下載後的雜湊驗證會失敗。

## [0.1.0] - 2026-12-08

### 新增
- 建立繁體中文（台灣用語）與簡體中文（中國用語）雙語合一在地化架構，啟動時自動依系統語系切換，也可以手動指定。
- Windows 改用獨立載入器，可直接透過 Nexus Mods／Vortex 解壓安裝或使用 PowerShell 一行安裝，不修改任何遊戲原檔，Steam 更新與驗證檔案完整性不會覆蓋模組。
- 一行安裝指令附選單：安裝、更新、切換遊戲語言、移除都用同一個指令；選單語言跟著系統語言顯示繁中、簡中或英文，也可以自行切換；更新時保留原本的語言設定。
- 內建雙語品質檢查閘門與雙欄軍事術語表，確保繁簡獨立用語不混用、不更動遊戲邏輯鍵值，且不影響試玩版既有功能限制。

> 技術要點：Windows 載入器以純 C 搭配 47 個 MASM 跳板轉發 `System32\hid.dll` 並修補本行程 IAT 的 `GetProcAddress` 攔截 `godotsteam_init`（MSVC `/MT` 編譯，僅相依 `KERNEL32.dll`）；介面文字走 Godot 原生 `TranslationServer`（保留 `node.text` 原文），自繪文字在 `draw_string` 等繪製呼叫的引數上查表（顯示端翻譯：遊戲邏輯、網路封包與存檔拿到的仍是英文原文）；附 Godot 的 ICU 斷行資料讓中文正確換行；修補過的腳本在開機時自我檢查，遊戲更新導致修補失效時提示重開並自動排除該檔；於 `_exit_tree()` 註銷 `Translation` 避免 Godot 關閉時崩潰；預留 `loader/mac/` 跨平台骨架待 Mac 實機驗證後發布。
