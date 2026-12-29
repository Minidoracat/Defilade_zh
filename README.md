# Defilade 繁簡中文化（Defilade_zh）

[![Nexus Mods][nexus-badge]](https://www.nexusmods.com/defilade/mods/36)
[![YouTube 安裝教學](https://img.shields.io/badge/YouTube-%E5%AE%89%E8%A3%9D%E6%95%99%E5%AD%B8%EF%BC%88%E7%B9%81%E4%B8%AD%EF%BC%89-red?logo=youtube)](https://www.youtube.com/watch?v=xfdFWiTt1wg)
[![B站 安装教学](https://img.shields.io/badge/bilibili-%E5%AE%89%E8%A3%85%E6%95%99%E5%AD%A6%EF%BC%88%E7%AE%80%E4%B8%AD%EF%BC%89-00a1d6?logo=bilibili&logoColor=white)](https://www.bilibili.com/video/BV1YHCBz9EYq)

為 Steam 戰術即時戰略遊戲 **Defilade** 打造的**獨立繁體中文（台灣用語）與簡體中文（中國用語）**雙語在地化模組。

**v0.5.3 支援 Windows 與 [macOS（Apple Silicon）](#安裝方式macos)** 的 Steam 正式版（搶先體驗 v0.1.280，Build 27745522）。繁中、簡中各 12,964 條。試玩版已下架，不再支援。

**覺得官方簡中的字太小？** 正式版內建簡中，但「快捷鍵」等頁面的說明字偏小，讀起來比較吃力。模組的簡中採用 **Noto Sans SC**，筆畫較粗，小字更容易辨認。繁中則採用 **Noto Sans TC** 和台灣慣用的軍事、介面用語。

## 一行安裝或更新

先關閉遊戲，複製對應平台的指令，貼到下列程式中執行。

**Windows｜PowerShell**

```powershell
irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1 | iex
```

**macOS（Apple Silicon）｜終端機**

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.sh)"
```

之後可用同一行指令更新、切換語言或移除。

安裝工具不再尋找試玩版。要移除試玩版裡的舊中文化，請執行下列指令。Windows 也可以直接刪掉試玩版資料夾裡的 `hid.dll` 與 `defilade_zh/`；macOS 要手動刪除的項目見[安裝方式（macOS）](#安裝方式macos)。

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1))) -GameDir "<試玩版資料夾>" -Uninstall
```

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.sh)" _ --game-dir "<試玩版資料夾>" --uninstall
```

連不上 GitHub 或想手動安裝？請看 [Windows](#安裝方式windows) 或 [macOS](#安裝方式macos) 的鏡像指令與安裝說明。

## 模組特色

- **免前置依賴**：只需要安裝這一個 MOD，不需要先安裝其他腳本擴充器或前置載入器，並與既有社群模組保持和平共存。
- **零改遊戲原檔**：Windows 不動 `Defilade.exe`、`Defilade.pck` 或任何 Steam 原檔；macOS 只在 `Defilade.app` 裡新增一個檔案，不修改、不改名任何原檔。Steam 更新與「驗證遊戲檔案完整性」不會覆蓋載入器。
- **繁簡獨立翻譯**：繁中與簡中都由三個 AI 模型各自從英文逐行翻譯，簡中採用中國大陸慣用語，不做機械簡繁互轉（見[翻譯方式](#翻譯方式)）。
- **雙語合一、自動偵測**：可跟著作業系統選擇繁中或簡中，也可以手動指定語言或停用補丁，改用遊戲原本的語言。

### 官方簡中與模組簡中：文字量差多少？

只看 Steam 正式版 v0.1.280（Build 27745522），**模組簡中的漢字數約為官方簡中的 2.12 倍**。

| 統計項目 | 官方簡中 | 模組簡中（v0.5.3） | 比官方多 |
|---|---:|---:|---:|
| 翻譯條目 | 6,853 條 | 12,964 條 | 6,111 條（+89.2%） |
| 譯文漢字數 | 72,919 字 | 154,523 字 | 81,604 字（+111.9%） |

一個按鈕名稱和一整段百科說明都可能只算一條，所以也列出譯文中的漢字數。同一句英文在不同情境下可能分開翻譯，條目差額不等於官方漏翻的句數。

### 快捷鍵說明：小字比較

同一段「選項 → 快捷鍵」說明，上方是官方簡中，下方是模組簡中。可以比較「按住 SHIFT」這行的筆畫與用詞。

![官方簡中與 Defilade_zh 簡中的快捷鍵說明實拍，補丁的標題和內文筆畫較粗](docs/zh-cn-fonts.png)

兩張原圖皆為 1512 × 850，同一台電腦、同一位置等比例裁切，未調整亮度、對比或銳利度。

### 官方簡中與補丁簡中：主選單與更新說明

兩張都是 Windows 正式版 v0.1.239 的完整主選單（1920 × 1080），右側已展開同一則更新說明。可以比較左側選單的字型，以及右側內文的翻譯。點圖可看原尺寸。

**官方簡中**：選單已中文化，這一版的更新說明內文仍是英文。

![官方簡中完整主選單，右側展開 v0.1.239 英文更新說明](docs/zh-cn-menu-official.png)

**補丁簡中（Defilade_zh v0.3.1）**：選單與更新說明使用 Noto Sans SC，更新內容也翻成了簡中。

![補丁簡中完整主選單，右側展開 v0.1.239 簡中更新說明](docs/zh-cn-menu-patch.png)

---

## 安裝方式（Windows）

### 方式一：一行 PowerShell 指令（推薦）

先關閉遊戲，在 PowerShell 執行[開頭的 Windows 指令](#一行安裝或更新)。連不上 GitHub 時改用鏡像：

```powershell
irm https://defilade.minidoracat.com/install.ps1 | iex
```

每次都用原指令即可。安裝工具會透過 GitHub API 重新取得，鏡像則直接提供完整工具。若 API 拒絕請求或限流，會改用 GitHub Raw，這時可能暫時看到舊選單。要離線使用，請先另存 [完整 PowerShell 腳本](scripts/install.ps1) 和安裝包，再用 `-ZipPath` 指定安裝包。

開啟選單會查一次補丁最新版，並標出哪些安裝「有新版」。查詢失敗時按 `R` 重查，不會直接安裝；仍可切換補丁語言或移除。用 `-ZipPath` 指定本機安裝檔時不連線查版號。

正式版裝在多個遊戲庫時，先選要管理的那一份（第一頁會列出完整路徑），按 `T` 可重選。只找到一份時直接進入操作選單。操作前可核對完整路徑，每次只改選中的那一份。

- **安裝／更新**：從 GitHub Releases 下載最新版並驗證 SHA-256 雜湊（鏡像指令改從鏡像下載）。之後要更新，再執行同一個指令即可，原本的語言設定會保留。
- **切換補丁語言**：自動、繁體中文、簡體中文（補丁譯文），或停用補丁。停用不會改寫遊戲內的語言設定。
- **移除中文化**：確認目標後輸入 `y`，刪除該份遊戲的補丁與設定。其他遊戲庫的正式版仍有補丁、手動指定目錄或無法檢查所有遊戲庫時，保留共用快取和略過更新的紀錄。
- **選單語言**：預設跟著系統語言（繁中、簡中或英文）。按 `L` 只切換選單，不改補丁語言，也不會重新查詢版本。

不顯示選單時，**會處理所有找到的正式版，移除也一樣**；只要處理一份時，用 `-GameDir` 指定遊戲資料夾。

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.ps1))) -NoMenu -Lang zh_TW
# -Lang 可填 auto、zh_TW、zh_CN、en（停用）；省略 -Lang 時保留原設定。移除用 -Uninstall
```

### 方式二：手動解壓

1. 從 [GitHub Releases](https://github.com/Minidoracat/Defilade_zh/releases/latest)、[鏡像下載頁](https://defilade.minidoracat.com/releases/latest) 或 [Nexus Mods](https://www.nexusmods.com/defilade/mods/36) 下載 Windows 版 zip。正式版請確認補丁為 **v0.3.0 以上**，並一起更新下列兩項，不要沿用舊版 `hid.dll`。
2. 解壓到遊戲根目錄（與 `Defilade.exe` 同一層），確保目錄內出現：
   - `hid.dll`
   - `defilade_zh/` 資料夾
3. 直接從 Steam 啟動遊戲即可。

### 解除安裝

執行上面的同一個指令，選 `[3] 移除中文化與設定`；或直接刪除遊戲目錄中的 `hid.dll` 與 `defilade_zh/` 資料夾即可恢復原版。

<a id="win11-sac"></a>

### Windows 11 打不開怎麼查

Windows 11 有一項安全功能叫「智慧型應用程式控制」（簡體介面是「智能应用控制」，英文是 Smart App Control），會擋下它不認得、又沒有數位簽章的檔案。中文化的 `hid.dll` 目前沒有數位簽章，在開著這項功能的電腦上可能被擋，遊戲就打不開。有玩家回報關掉它之後就能正常啟動，不過我們還沒有拿到封鎖紀錄，不能確定每個打不開的情況都是它造成的。

1. **先移除中文化，確認原版能開**：再執行一次安裝指令，選 `[3] 移除中文化與設定`，然後開遊戲。要選「移除」；選「停用補丁」時 `hid.dll` 還在，測不出來。移除後能開，問題就和中文化有關。
2. **看這項功能是不是開著**：打開「Windows 安全性」→「應用程式與瀏覽器控制」→「智慧型應用程式控制」，看現在是開啟、評估還是關閉。只有「開啟」會擋檔案。看就好，不用改。
3. **看有沒有封鎖紀錄**：打開「事件檢視器」→「應用程式及服務記錄檔」→ Microsoft → Windows → CodeIntegrity → Operational，找打不開那個時間的事件 **3077**。裡面寫到遊戲資料夾的 `hid.dll`，就是被 Windows 擋下了；原則名稱是 `VerifiedAndReputableDesktop`，才是這項功能擋的（公司或學校管理的電腦，也可能是管理原則擋的）。
4. **回報**：到 [GitHub Issues](https://github.com/Minidoracat/Defilade_zh/issues/new/choose) 選「安裝或執行問題」，附上事件 3077 的截圖，記得遮住使用者名稱。沒有找到 3077 也可以回報，請寫上第 1、2 步的結果。

確認是它擋下的話：

- **想保留這項保護**：先移除中文化，遊戲可以照常玩；簡體中文可以用遊戲內建的。
- **不建議為了中文化關掉它**：微軟沒有提供「只放行這一個檔案」的方法。關掉整項功能後，整台電腦都會失去這項保護，不只這個遊戲；防毒等其他安全機制也仍可能擋下檔案。
- **已經關掉了**：更新到最新的 Windows 11 後，通常可以在同一頁重新打開，但有些電腦不行，例如關閉了選擇性診斷資料的，要重設或重灌才能再開。詳見微軟的[常見問題](https://support.microsoft.com/en-us/windows/security/threat-malware-protection/smart-app-control-frequently-asked-questions)。

安裝工具裝完時會讀一次這項功能的狀態，開著才多顯示一行提醒；只讀取，不會更改設定，也不會送出。

---

## 語言切換與設定

啟用補丁時，畫面以補丁選擇的語言為準。要改用官方簡中，請先在安裝工具停用補丁並重新啟動遊戲，再到 Options → Language 選「简体中文」。補丁不會清除遊戲原有的語言偏好。

建議用安裝指令的選單切換語言。也可以直接編輯遊戲目錄內的 `defilade_zh/config.cfg`（UTF-8 純文字）：

```ini
[defilade_zh]
lang = "auto"           ; auto（依系統語系）| zh_TW（繁體台灣）| zh_CN（簡體中國）| en（停用）
check_update = true     ; 進主選單時查一次有沒有新版中文化
log_missing = false     ; 除錯用：記錄未翻譯字串到 user://defilade_zh/misses_<語系>.tsv
disable_sentry = true   ; 啟用中文化時停用錯誤回報，避免將模組相關紀錄送給開發者
```

修改後重新啟動遊戲即生效；用安裝指令更新中文化時這些設定會保留，手動解壓會換回預設值。

**新版提示**：有新版中文化時，主選單右上角會出現提示卡，可以複製更新指令，或打開下載頁（繁中是 GitHub、簡中是鏡像）與 Nexus Mods；「這版不再提醒」會略過這一版，到下一版才再出現。檢查方式是每次開遊戲、進主選單時查一次最新的版本號：繁體中文向 `github.com` 送一次請求；簡體中文先問鏡像 `defilade.minidoracat.com`、`defilade-zh.pages.dev`，查不到再問 `github.com`。不送出遊戲或個人資料，也不會自動下載。不想連線就把 `check_update` 改成 `false`，或刪掉 `defilade_zh/update.gd`。從 Nexus Mods 下載的版本不含這個功能（解壓蓋在 GitHub 版上時，舊的 `update.gd` 會留著，要自己刪）。

**鏡像**：`defilade.minidoracat.com`（備用網址 `defilade-zh.pages.dev`，內容相同）是作者在 Cloudflare 上架的轉發站，程式在 [`mirror/_worker.js`](mirror/_worker.js)。鏡像不快取安裝腳本，補丁最新版號快取 30 秒。用鏡像指令時先從鏡像下載補丁、失敗才連 GitHub；GitHub 的指令只連 GitHub。自動下載的補丁壓縮檔會驗證 SHA-256。

---

## 安裝方式（macOS）

**Steam 正式版（Apple Silicon）。** 請用 v0.3.1 以上，並一起更新載入器和譯文。先前已在 Mac 從 Steam 啟動正式版並看到繁中主選單；v0.3.1 調整載入順序後做了 macOS 建置、簽章和安裝測試，未在 Mac 重跑遊戲。

先關閉遊戲，在「終端機」執行[開頭的 macOS 指令](#一行安裝或更新)。連不上 GitHub 時改用鏡像：

```bash
/bin/bash -c "$(curl -fsSL https://defilade.minidoracat.com/install.sh)"
```

和 Windows 一樣，原指令會自動重新取得安裝工具。要離線使用，請先另存 [完整 Bash 腳本](scripts/install.sh) 和安裝包，再用 `/bin/bash install.sh --zip <安裝包路徑>` 執行。

開啟選單會查一次補丁最新版。查詢失敗時按 `R` 重查，指定 `--zip` 時只顯示本機來源。正式版裝在多個遊戲庫時先選一份，第一頁會列出完整路徑。按 `T` 重選或按 `L` 切換選單語言，都不會重查或改動補丁。操作選單會顯示完整路徑，每次只改選中的那一份。

不顯示選單時，**會處理所有找到的正式版，移除也一樣**；只要處理一份時，用 `--game-dir` 指定遊戲資料夾。

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Minidoracat/Defilade_zh/main/install.sh)" _ --no-menu --lang zh_TW
# --lang 可填 auto、zh_TW、zh_CN、en（停用）；省略時保留原設定。移除用 --uninstall
# 用下載好的安裝檔：加上 --zip ~/Downloads/Defilade_zh-macos-vX.Y.Z.zip（Safari 自動解開成資料夾時，改填那個資料夾）
```

安裝內容（遊戲資料夾就是 Steam「瀏覽本機檔案」打開的那一層）：

- `Defilade.app/Contents/MacOS/libgodotsteam.macos.template_release.universal.dylib`：載入器（遊戲原本的同名檔在 `Contents/Frameworks/`，不會被動到）
- `defilade_zh/`：放在 `Defilade.app` 旁邊

移除：執行同一個指令選 `[3] 移除中文化與設定`，或刪除上面這兩樣。若 macOS 跳出「終端機想要修改其他 App」或安裝時說不允許寫入，請到「系統設定 → 隱私權與安全性 → App 管理」允許你用的終端機 App。遊戲更新後若無法啟動，先用同一個指令移除中文化。

---

## 翻譯方式

每一條要翻譯的遊戲字串都由三個 AI 模型逐行翻譯。繁體和簡體各自從英文原文翻譯，不使用 OpenCC 或任何簡繁轉換工具，所以台灣和中國的用語各用各的（例：戰車／坦克、預設／默认、公尺／米）。

從 v0.3.7 發布後的新批次起，初譯和匿名裁定都只用 **GPT-6.3 Astra** 作為 Astra 模型。既有譯文不因這次調整而重翻。

1. **三個模型各自翻譯**：Claude Opus 5.5、Gemini Neon、GPT-6.3 Astra 拿到同一批英文原文、字串在遊戲腳本裡的出處和術語表，各自翻出繁中與簡中，互不參考。
2. **比對與裁定**：三份相同就直接採用；不同時，隱去模型名稱、打亂候選順序，再由 GPT-6.3 Astra 在獨立對話中分別為繁簡選譯或改寫，並按遊戲情境校對。
3. **自動檢查**：`scripts/verify.py` 檢查佔位符、BBCode、前後空白與換行、術語表和兩岸用語，再用實機截圖核對排版。
4. **防止簡繁轉換**：`scripts/translate_batch.py merge` 不收少了任何一個模型譯文的新字串；`scripts/verify.py` 不讓轉換工具進到專案的程式與依賴，並檢查轉換常留下的痕跡（例如簡中出現「」引號或「公尺」，繁中出現“”引號或「爲」字）。
5. **遊戲改版**：新字串照同一流程補譯（[翻譯指南](docs/translation-guide.md)第 4 節）。已經翻好的條目若要修正（例如統一譯名），直接改那一條，繁簡分開改。

看到不通順或錯誤的翻譯，歡迎到 [Issues](https://github.com/Minidoracat/Defilade_zh/issues) 回報。

---

## 回報問題與社群

- 翻譯錯誤、漏翻（還是英文）、文字被截斷：到 [GitHub Issues](https://github.com/Minidoracat/Defilade_zh/issues/new/choose) 選「翻譯問題」，附上遊戲畫面截圖就能送出。
- 安裝指令出錯、遊戲打不開或閃退：選「安裝或執行問題」，附上錯誤畫面截圖。Windows 11 打不開時，可以先照[這幾步](#win11-sac)查原因。
- 想先問問看或聊天：作者 Minidoracat 的 [Discord 社群](https://discord.gg/Gur2V67)。
- 想確認是不是中文化造成的，看遊戲進不進得去：
  - **完全打不開**：在安裝工具選 `[3] 移除中文化與設定`，再重新啟動遊戲。
  - **進得去但有問題**：選 `[2] 切換補丁語言或停用補丁` → `[4] 停用補丁`，再重新啟動遊戲。停用後載入器的檔案還在、仍會載入，但不會啟用中文化，遊戲內建回報功能也會恢復。
- 原版仍會發生的問題，請到 [Steam 討論區](https://steamcommunity.com/app/5246700/discussions/) 回報給開發者 RBGames。

---

## 開發與驗證

本專案使用 Python（`uv`）、MSVC（編譯 Windows `hid.dll`）與 Xcode 指令列工具（編譯 macOS 載入器）：

```powershell
# 品質閘門（佔位符、BBCode、鍵值保護、術語表、兩岸用語隔離、簡繁轉換工具、正則樣板測資）
uv run scripts/verify.py

# 執行單元測試（tests/test_macos.py 只在 macOS 執行）
uv run pytest

# 編譯 Windows hid.dll（需 MSVC Build Tools）
loader\win\build_win.bat

# 編譯 macOS 載入器（在 Mac 上執行，Universal 2）
sh loader/mac/build_mac.sh

# 打包發布壓縮檔與 SHA256SUMS.txt（--platform win64|macos；--download：快取缺少字型、ICU 斷行資料或授權檔時先下載到 fonts_cache/；
# --nexus：上傳 Nexus Mods 的版本，不含版本檢查，輸出到 dist/nexus/）
uv run scripts/build.py --download
```

詳細架構與翻譯規範請見：
- 架構與載入原理：[docs/architecture.md](docs/architecture.md)
- 翻譯指南與術語規範：[docs/translation-guide.md](docs/translation-guide.md)

---

## 免責聲明與授權

本專案為非官方社群在地化作品，與遊戲開發者 RBGames 無關；本倉庫不包含任何遊戲原版執行檔、封包、反編譯原始碼或音畫資源。若遊戲更新後發生語言衝突或導入反作弊系統，請先移除本模組。

- **程式碼（C 載入器、GDScript、Python 腳本、安裝腳本）**：[MIT License](LICENSE)
- **本專案的繁體與簡體中文譯文（`data/*.po`、`data/patterns.json`）與術語表（`glossary/*.tsv`）**：[CC BY-NC 4.0](LICENSE-CC-BY-NC-4.0.txt)（姓名標示－非商業性 4.0 國際）
  - 可為非商業目的分享、改作。分享時須標示作者 Minidoracat、[專案來源](https://github.com/Minidoracat/Defilade_zh)及授權（附上全文或[授權連結](https://creativecommons.org/licenses/by-nc/4.0/)）。如有修改，須註明並保留先前的修改標示。
  - 商業使用須事先另取得 Minidoracat 的書面許可。這次變更不撤回先前依 CC BY 4.0 授出的權利。
  - 授權不涵蓋遊戲原文、素材或其他第三方內容。發布包的 `defilade_zh/licenses/` 附有[適用範圍與署名說明](NOTICE-TRANSLATIONS.txt)及授權全文。
- **字型（Noto Sans TC / Noto Sans SC）**：SIL Open Font License 1.1（由建置腳本自 Google Fonts 下載打包，授權全文附在發布包的 `defilade_zh/licenses/`）
- **ICU 斷行資料（`defilade_zh/icudt_godot.dat`，取自 Godot 4.7.1-stable）**：Unicode License V3（授權全文附在發布包的 `defilade_zh/licenses/ICU-LICENSE.txt`）

<!-- Nexus 不在 shields.io 內建圖示裡，圖示取自 nexusmods.com/icon.png 縮成 32px 內嵌 -->
[nexus-badge]: https://img.shields.io/badge/Nexus_Mods-Defilade__zh-d98f40?logo=data%3Aimage%2Fpng%3Bbase64%2CiVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAIGUlEQVR4AayXe1BU1x3Hv%2FfuuspDEfDFI0rVoihWSxo0aVIxEV%2FYsSSmYsLUFG2ZEmrTqVFEM5lMBNHYaWqJGdtITcdUbEyoU%2FGFidikUUlDtaIoVYoW0KiAqDxcdu%2Ft93d277KLTPtPmPM5v8c53PM75%2F7OuWd1fPV%2FD%2FGRy8h%2BLzmUY0i%2Fpb8AbOw5mswmSSSC%2BJepNFaSTWQX%2BTMpIfnkdVJJ3iFpXn5DKb6fUzpIQOkbwEi2lpJ6UkG%2BINfIJ%2BRNcoGcJr8mq8nzZBH5ISkg68lYYo%2BMjIRAXcaIoywi8gwZg6qnSKNHA6RBBl9Mh6wChSoS9ePUfkYmkP9ZQkJCsGbNGlRWViry8%2FPhcMgjINVP%2BM8yxkhKVawApPFVelII4sd9DblJQVj%2BjUFIjrIjdrAOTQNihzowNyEcGxfF4WDOZJxZ%2B018vnoajuQm4s3FYzE3eQLKy8tRVFSExMRERUFBAUpLSxEdHS2PFmSMYipqkjoVKS%2ByWk5Ux3ff2Y5fzhqMbalDUPH9cBxZEoG%2FZI3H0ZVTsC97ElY9FYvZE8MxKSoE02JDMSt%2BKF6cl4j9H76PmTNnymMCSE9Pxwfv7VQT8zakU8YQSABjqEhScaUcKC4uxoyUVGgTZtENDAoJxvgEzm7qKIwbFgSbril%2FQKXboT%2BWDXvMlAC3GMaVL9Dzuwwk7c%2FEnLDr4hJk9vGiSABpVCTrsWrVKki0tGGb8zIwIg7a8ChoA%2BQNibd%2FtNHTocWnBjSa7h64P38Xrj05MC8eU21dLlNJb9UqUgJYQEWXjF26dClVT9HHPAzbrBwOPsjj6K8eOBhwhEKfsRyabUBAD%2BPMXphVO6E5OMTAIHRz8LM3XVYfJ5UGol6ByH7Rk56D9uiPAVv%2FK6AlvwA9dR0Qpl6n7xnG5b%2FCPMmjwHAxMDu0yJFo6jDRfM%2Bw%2BlRR8a3A%2BzRcLS0t2LVLzhVa3qJxVrakpdDnvgoMHqUC0R7jTrIP9PRoqYc%2B9nHOMthjszbvXIPxCc8et0ySDhZ5hfXmUDT1BiDnC1ugVuBjaleJSsDjx4%2BLGoA%2B7juwPb0V%2BoIN0BPmA0OiVLt55ZSS%2FpXZypXtbPV3KX18TBhiwhxKZzWPqKKz%2Fg%2F5I0FHRwc2rs6Gq%2BmsmAFoHFSPexRacDi0EQmeto5bMG%2F%2By6N7a23ERGjTl3utXhEXMQiTuW29HjnQ5EhXKyC%2BLqmE%2BaN7gEPrYdQegGSy%2BPqi891bPsO7CmZ7M9wVhXCXrWTylVjNPinbNyU%2BzGdTmUl8AYwXQ5g0iu%2BTS2h8%2FAaMA6%2BoGZrOTmnyoYVFA9FqAjDP7Yfrg1y4%2F7AE5oWDQCtfgeu%2Br6%2B%2FMi0mxN9Umat7PRFeifBgu0dlBpsNf4P7Q86osdrjYy1L7v47k%2FXeLVosd5qA5jNUvCVkGLRJadCe%2BCkg29TrFhHdmwNiBgRwTzyCw6aJ6EXTYN7h8n5UBFdJOtylWTBPbAdkYKvXkBhu12zYMkpgzyqD7ak8aEO4SqZp9VDS6Q6wQ8VprQCnISYn0967fZTn%2Fl2Y3Fbm%2BXKASad8Uskr4MCiInQYbN%2FKhDb868qUSotNUjtHi%2Fs2wKNafG2dLhEWraI8EMDppg7xP4js%2FQgezRPnw%2FaDPbA%2FUwxt8kJPP74CSUKP4ak1R7AKSF%2FwOvQnXwaCI3D%2Beqen0VNfEmEFcEgMobKuHW4jYKnEDS05C7b0rbCl5kMlIb36mOmsPcWo2ulR%2BtRymOkJPO3nbcDBqwP8W4PEsAKoo3GR4Ny1DjS0dosagHlqB8wbciHqdaslZ9KJx7xRC7OzDUbDCeaMXKLE24t8Kddu3o4QXli83ucoH7ICoI5DUjUxBy41tYsaCJdQ4ysIdAKatQpyBNce5NZdr3aOfA%2FQ50%2FuCrm5uZZ3NJUndVZWeViUmFAdY7XbMHv8kpEfI53bSk5D6SPI2WDUfwpEyhWQHu5987O3AfkG3L0O4%2FBrcFfvfuAwy8zMtO6Kst%2BftQKI4COSCaIZQEyIBrPlS%2F4zs5YZrM1YAfkeSLuP9iYYFQU89fp%2F9xKIeeK3MKrVKe%2F7t76KFUAcG9SXYspwOwbZNeB%2BF0ynweTjJ3fqYvj%2FyRFtnNwBOHl8cJv6t%2FnrZk833Me2weCtyPLv3r0b8uWlbZADVgCyArSBIBmcmlzJ7Eu2wfbIMkgm0%2BUrZl0FzKunfHZ%2FirxC8yaT8UYD3EfeUF3KysqwZcsWpbO6SsqtAGQXuOnAkfZRqF64CwN%2BVAqdtyLx%2BSNfSuMznoQ8qv39osv2vXyrC4fPXMel2np0d3j2vVzJTlZWQBLQ6XRKV6m2UrliBdBEo4yg7vK%2F8czzL0CiFdsfuSssfPpZvHWoBsfqbuN04z2c57Y9eqENWz5qxKLt5zF761l8t%2BQS5uxpReqf2pBTcQe%2FOHYXy1Zko7m52Xoc3x%2FeEsMKQGYv%2B6NSnNIxIyMD69atQ01NjSIvLw9paWk4XHURL%2B2tx5ziGjyy%2BTSmbvwH5m87h7X7GnC4tg2Nt52QT0DjXQNV11zY8c9uFFd3qYnJs4mM8RqlrAKsAGjjS1YZ5G3ClXKisLAQKSkpik2bNqkLC9v%2BX5EDTX66fcqOahBKKW5We4mMIWNRRUAA4pCGl6jkEX7YYUjGCrS5JyG%2FGTdQ500Uv6fcR94jm4n1020idXnGE5RRRM4XubPLgREwONseCEB8EvWvqKQQftQhuSGsoC2%2BVygLSRb5Hskka4gkVR2lf2mlUU2OEsl6WQWqveW%2FAAAA%2F%2F%2FHmgLzAAAABklEQVQDALfQnsDP6E1ZAAAAAElFTkSuQmCC
