# 更新紀錄

本專案使用 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/) 格式。

## [Unreleased]

### 新增
- 建立繁體中文（台灣用語）與簡體中文（中國用語）雙語合一在地化架構，啟動時自動依系統語系切換，也支援於設定檔手動指定。
- Windows 改用獨立載入器，可直接透過 Nexus Mods／Vortex 解壓安裝或使用 PowerShell 一行安裝，不修改任何遊戲原檔，Steam 更新與驗證檔案完整性不會覆蓋模組。
- 內建雙語品質檢查閘門與雙欄軍事術語表，確保繁簡獨立用語不混用、不更動遊戲邏輯鍵值，且不影響試玩版既有功能限制。

> 技術要點：Windows 載入器以純 C 搭配 47 個 MASM 跳板轉發 `System32\hid.dll` 並修補本行程 IAT 的 `GetProcAddress` 攔截 `godotsteam_init`（MSVC `/MT` 編譯，僅相依 `KERNEL32.dll`）；執行期分為 Control 原生 `TranslationServer`（保留 `node.text` 原文）與自繪腳本本機 `.gdc` 字串常數 zip 疊加兩層，並於 `_exit_tree()` 註銷 `Translation` 避免 Godot 關閉時崩潰；預留 `loader/mac/` 跨平台骨架待 Mac 實機驗證後發布。
