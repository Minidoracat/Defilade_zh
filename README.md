# Defilade 繁簡中文化（Defilade_zh）

為 Steam 戰術即時戰略遊戲 **Defilade**（支援 Demo `5592220` 與正式版 `5246700`）打造的**獨立繁體中文（台灣用語）與簡體中文（中國用語）**雙語在地化模組。

- **免前置依賴**：只需要安裝這一個 MOD，不需要先安裝其他腳本擴充器或前置載入器，並與既有社群模組保持和平共存。
- **零改遊戲原檔（Windows）**：不動 `Defilade.exe`、`Defilade.pck` 或任何 Steam 原檔；Steam 更新與「驗證遊戲檔案完整性」不會覆蓋載入器。
- **繁簡獨立翻譯與專屬字型**：繁體採用台灣軍事與介面用語配 **Noto Sans TC**，簡體採用中國軍事與介面用語配 **Noto Sans SC**，絕不做機械簡繁互轉。
- **雙語合一、自動偵測**：依作業系統語系自動切換台灣繁中或中國簡中，也可以用安裝指令的選單手動指定語言或暫時切回英文。

---

## 安裝方式（Windows）

### 方式一：一行 PowerShell 指令（推薦）

先關閉遊戲，開啟 PowerShell 貼上並執行：

```powershell
irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1 | iex
```

指令會自動尋找 Steam 裡的 Defilade（試玩版與正式版），顯示安裝狀態與選單：

- **安裝／更新**：從 GitHub Releases 下載最新版並驗證 SHA-256 雜湊。之後要更新，再執行同一個指令即可，原本的語言設定會保留。
- **切換遊戲語言**：跟著系統語言自動選、繁體中文、簡體中文，或英文（暫時關閉中文化）。
- **移除中文化**：刪除 `hid.dll` 與 `defilade_zh/`，遊戲恢復原版。
- **選單語言**：預設跟著系統語言（繁中、簡中或英文），可以在選單裡切換。

不顯示選單、直接安裝或更新（選擇性）：

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1))) -NoMenu -Lang zh_TW
# -Lang 可填 auto、zh_TW、zh_CN、en；省略 -Lang 時保留原本的設定；改成 -Uninstall 則是移除
```

### 方式二：手動解壓（支援 Vortex）

1. 從 [GitHub Releases](https://github.com/Minidoracat/Defilade_zh/releases/latest) 下載 `Defilade_zh-win64-vX.Y.Z.zip`（Nexus Mods 頁面之後上架）。
2. 使用 Vortex 直接安裝，或手動解壓到遊戲根目錄（與 `Defilade.exe` 同一層），確保目錄內出現：
   - `hid.dll`
   - `defilade_zh/` 資料夾
3. 直接從 Steam 啟動遊戲即可。

### 解除安裝

執行上面的同一個指令，選「移除中文化」；或直接刪除遊戲目錄中的 `hid.dll` 與 `defilade_zh/` 資料夾即可恢復原版。

---

## 語言切換與設定

建議用安裝指令的選單切換語言。也可以直接編輯遊戲目錄內的 `defilade_zh/config.cfg`（UTF-8 純文字）：

```ini
[defilade_zh]
lang = "auto"           ; auto（依系統語系）| zh_TW（繁體台灣）| zh_CN（簡體中國）| en（停用）
log_missing = false     ; 除錯用：記錄未翻譯字串到 user://defilade_zh/misses_<語系>.tsv
disable_sentry = true   ; 啟用中文化時停用錯誤回報，避免將模組相關紀錄送給開發者
```

修改後重新啟動遊戲即生效；更新中文化時這些設定會保留。

---

## macOS 支援狀態

跨平台程式碼架構與 `loader/mac/` 骨架已預留，待 Apple Silicon / macOS 實機測試驗證簽章與 Steam 啟動後再正式發布 macOS 安裝包。

---

## 開發與驗證

本專案使用 Python（`uv`）與 MSVC（僅編譯 Windows `hid.dll`）：

```powershell
# 品質閘門（佔位符、BBCode、鍵值保護、術語表、兩岸用語隔離、正則樣板測資）
uv run scripts/verify.py

# 執行單元測試
uv run pytest

# 編譯 Windows hid.dll（需 MSVC Build Tools）
loader\win\build_win.bat

# 打包發布壓縮檔與 SHA256SUMS.txt（--download：快取缺少字型、ICU 斷行資料或授權檔時先下載到 fonts_cache/）
uv run scripts/build.py --download
```

詳細架構與翻譯規範請見：
- 架構與載入原理：[docs/architecture.md](docs/architecture.md)
- 翻譯指南與術語規範：[docs/translation-guide.md](docs/translation-guide.md)

---

## 免責聲明與授權

本專案為非官方社群在地化作品，與遊戲開發者 RBGames 無關；本倉庫不包含任何遊戲原版執行檔、封包、反編譯原始碼或音畫資源。若未來官方推出內建中文或導入反作弊系統，請先移除本模組。

- **程式碼（C 載入器、GDScript、Python 腳本、安裝腳本）**：[MIT License](LICENSE)
- **繁體與簡體中文譯文（`data/*.po`、`data/patterns.json`、`glossary/*.tsv`）**：[CC BY 4.0](LICENSE-CC-BY-4.0.txt)
- **字型（Noto Sans TC / Noto Sans SC）**：SIL Open Font License 1.1（由建置腳本自 Google Fonts 下載打包，授權全文附在發布包的 `defilade_zh/licenses/`）
- **ICU 斷行資料（`defilade_zh/icudt_godot.dat`，取自 Godot 4.7.1-stable）**：Unicode License V3（授權全文附在發布包的 `defilade_zh/licenses/ICU-LICENSE.txt`）
