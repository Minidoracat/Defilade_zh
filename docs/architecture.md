# Defilade_zh 架構與技術設計

## 1. 載入入口與跨平台設計

### Windows（主線發布：`hid.dll` 代理）
- `Defilade.exe`（自編 Godot `4.7.1` release template）靜態載入系統 `HID.DLL`（47 個具名匯出，相依於已在記憶體中的系統核心 DLL）。
- `loader/win/hid_proxy.c` 搭配 `hid_stubs.asm`（47 個零開銷跳板）原樣轉發 `System32\hid.dll` 的所有匯出，不改變任何輸入裝置行為；同時在 `DllMain` 修補主程式 `Defilade.exe` 自身的 IAT `KERNEL32.dll!GetProcAddress`。
- 當引擎呼叫 `GetProcAddress(..., "godotsteam_init")`（或 `sentry_gdextension_init`）載入 GDExtension 時，載入器包裝其初始化回呼：
  - `GDEXTENSION_INITIALIZATION_CORE`：依 `config.cfg`（預設開啟）清空 `sentry/options/dsn` 並將 `sentry/options/sample_rate` 設為 `0.0`，避免將模組期間的錯誤送給開發者。
  - `GDEXTENSION_INITIALIZATION_SCENE`：註冊 `autoload/DefiladeZh = "*<UTF-8 絕對路徑>/defilade_zh/bootstrap.gd"`。
- 以 MSVC `/LD /O2 /MT /W4 /WX` 編譯，CI 與 `scripts/build.py` 強制斷言 DLL 僅相依 `KERNEL32.dll` 並匯出 `defilade_zh_loader_version` 識別標記。
- **優點**：完全不動任何遊戲原檔（不改名、不修改 `Defilade.exe` 或 `Defilade.pck`），Nexus Mods／Vortex 可直接解壓部署，Steam 更新與驗證完整性不會覆蓋載入器，並與其他載入點（如 `libsentry`、`avrt.dll`、`dwmapi.dll`）和平共存。

### macOS（跨平台骨架，待實機驗證後發布）
- 實機傾印 `res://addons/godotsteam/godotsteam.gdextension` 已確認 macOS 正式版相依路徑為 `res://addons/godotsteam/osx/libgodotsteam.macos.template_release.universal.dylib`。
- `loader/mac/proxy_mac.c` 以純 C 編譯為 Universal 2（`arm64 + x86_64`）轉接 `libgodotsteam` dylib，轉發 `godotsteam_init` 並註冊 `autoload/DefiladeZh`。
- 因 macOS 具 Hardened Runtime 與 Library Validation，安裝腳本須備份原 dylib、清除 quarantine（`xattr -cr`）並進行本機 ad-hoc 簽章（`codesign --force --sign -`）。
- 依專案發布門檻，macOS 產物在 Apple Silicon Mac 實機驗證完畢前不隨正式 Release 發布。

---

## 2. 兩層雙語執行期翻譯架構

遊戲本身未啟用 Godot 在地化（`internationalization/locale/translations = []`），但內建 `TextServer` 實測已具備 `ICU / HarfBuzz / Graphite (Built-in)` 與 `FEATURE_BREAK_ITERATORS = true`。大量戰場 HUD、互動教學與懸浮卡直接透過 `Dossier.words()`／`draw_string()` 繪製；同時反編譯實證顯示，主選單等標準 UI 控制項會讀取 `Button.text` 進行邏輯判定（例如 `DEMO_FRONT.first_locked(row.text)` 與 `DEMO_FRONT.mode_locked(b.text)`）。

因此執行期嚴格分為兩層：

| 層級 | `msgctxt` | 適用範圍 | 機制 | 關鍵保證 |
|---|---|---|---|---|
| **第二層（優先）** | `ui` | `MenuStyle`、`Button`、`Label`、`RichTextLabel.text`、`OptionButton`、`CheckBox`、`tooltip_text` | 單一自訂 `Translation` 註冊至 `TranslationServer`（精確查表 → 快篩正則樣板 → 4,096 筆上限快取） | **不改變 `node.text` 原文**，確保試玩版鎖定與介面比對邏輯 100% 完好 |
| **第一層（自繪與資料專用）** | `script` | 不經過 `TranslationServer` 的自繪文字（`hover_plate`、`ui_guide_*`、`first_battle_*`、`squad_talk`、`interrogation`、`speech_bubbles` 等）、`Assets/Campaign/book/*.json` 顯示名與 `Assets/Audio/tutorial/tutorial.json` 旁白字幕 | 啟動時於玩家本機讀取引擎解密後的 `.gdc`／JSON，精準解析 `GDScriptTokenizerBuffer`（完整支援 `NIL`/`BOOL`/`INT`/`FLOAT`/`STRING`/`STRING_NAME`/`NODE_PATH`，全量 1,514 檔 100% 驗證），只替換 `TYPE_STRING (4)` 常數並打包成 `user://defilade_zh/overlay_<lang>.zip` 以 `load_resource_pack(..., true)` 疊加 | 不散布改過的遊戲檔；絕不修改 `STRING_NAME`、`NODE_PATH`、識別字或任何參與邏輯比對的字串；原檔雜湊變動時自動重建 |

### 關鍵防護與排版機制
1. **單一 `Translation` 封裝**：Godot 4 `TranslationDomain` 以無序 `HashSet` 儲存多個 `Translation`，因此只註冊一個 `translator.gd` 實例，確保「精確查表 → 正則樣板」順序固定。
2. **語系鎖定**：遊戲開機會將 `TranslationServer` 設回 `en`；`bootstrap.gd` 透過 `NOTIFICATION_TRANSLATION_CHANGED` 偵測並切回目標語系（`zh_TW` 或 `zh_CN`），確保 HarfBuzz 套用正確區域字形與中文斷行。
3. **退出前註銷防崩潰**：Godot 關閉時會先銷毀 GDScript 執行環境再釋放 `TranslationServer`；`bootstrap.gd` 在 `_exit_tree()` 與 `NOTIFICATION_PREDELETE` 主動呼叫 `TranslationServer.remove_translation()` 避免關閉崩潰。
4. **字型完全分流**：繁體載入 `NotoSansTC[wght].ttf`（台灣字形）、簡體載入 `NotoSansSC[wght].ttf`（中國字形），透過 `FontVariation` 動態掛到遊戲 `Inter` 字型（由 `res://Assets/UI/fonts/Inter.woff2.import` 讀取，不寫死雜湊）與 `ThemeDB.fallback_font`。
5. **自繪介面 CJK 避頭尾換行（零原始碼散布）**：反編譯確認 `ui_guide.gd`（`_wrap`）、`coach.gd`（`lines_of`）、`report_guide.gd`（`_wrap`）與 `command_wheel.gd`（`_two_lines`）採英文空格 `split(" ")` 手動斷行。`scripts/build.py` 於各群組譯文覆蓋率達標時自動在合法避頭尾斷行點注入 U+200B（零寬空白），`patcher.gd` 於玩家本機僅對這 4 個指定函式內的 `split(" ")` 與串接 `" "` token 做常數索引重導向（改指向追加的 `"\u200b"` 與 `""`），不影響同檔其他函式（如 `_key_parts`），且引擎格式變動時安全跳過。
6. **Sentry 阻斷實證**：反編譯 `scripts/core/sentry_report.gdc` 確認 `SentryReport._begin()` 於 `ProjectSettings` 的 `sentry/options/dsn` 為空字串時直接返回，不會啟動 SDK 或建立 `SentryReport` 節點；實機 `--headless` 注入後確認無 `[report] on: anonymous` 輸出且未產生新的本機工作階段檔。
