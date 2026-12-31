# Defilade_zh 架構與技術設計

## 1. 載入入口與跨平台設計

### Windows（主線發布：`hid.dll` 代理）
- `Defilade.exe`（自編 Godot `4.7.1` release template）靜態載入系統 `HID.DLL`（47 個具名匯出，相依於已在記憶體中的系統核心 DLL）。
- `loader/win/hid_proxy.c` 搭配 `hid_stubs.asm`（47 個零開銷跳板）原樣轉發 `System32\hid.dll` 的所有匯出，不改變任何輸入裝置行為；同時在 `DllMain` 修補主程式 `Defilade.exe` 自身的 IAT `KERNEL32.dll!GetProcAddress`。
- 當引擎呼叫 `GetProcAddress(..., "godotsteam_init")`（或 `sentry_gdextension_init`）載入 GDExtension 時，載入器包裝其初始化回呼：
  - `GDEXTENSION_INITIALIZATION_CORE`：依 `config.cfg`（預設開啟）清空 `sentry/options/dsn` 並將 `sentry/options/sample_rate` 設為 `0.0`，避免將模組期間的錯誤送給開發者。
  - `GDEXTENSION_INITIALIZATION_SCENE`：註冊 `autoload_prepend/DefiladeZh = "*<UTF-8 絕對路徑>/defilade_zh/bootstrap.gd"`。Godot 先載入中文化，再照原順序執行遊戲的自動載入項目，避免正式版 `TiltShift` 先快取英文介面腳本。
- 以 MSVC `/LD /O2 /MT /W4 /WX` 編譯，CI 與 `scripts/build.py` 強制斷言 DLL 僅相依 `KERNEL32.dll` 並匯出 `defilade_zh_loader_version` 識別標記。
- 發版時（`release.yml` 跑 `scripts/release_hid.py`）若 `loader/win`、`loader/include` 和最新一版 Release 相同，就沿用那一版 zip 裡的 `hid.dll`（先核對該版 `SHA256SUMS.txt`），不重新編譯：重編會改 PE 時間戳記，雜湊跟著變，防毒軟體可能把沒有信譽的新檔擋下（v0.2.5 有玩家遇到）。改了 loader 那一版才重編，之後各版再沿用它。
- **優點**：完全不動任何遊戲原檔（不改名、不修改 `Defilade.exe` 或 `Defilade.pck`），下載的 zip 解壓到遊戲資料夾即可部署，Steam 更新與驗證完整性不會覆蓋載入器，並與其他載入點（如 `libsentry`、`avrt.dll`、`dwmapi.dll`）和平共存。

### macOS（`libgodotsteam` 同名 dylib，只新增檔案）

v0.3.1 起兩個平台共用同一個 Release。`scripts/install.sh` 讀取套件內的 `VERSION`，避免把舊的試玩版套件安裝到正式版。鏡像僅在歷史版本 v0.3.0 的下載頁連到 macOS v0.2.5。
- 遊戲是 Godot `4.7.1` 自編版，`Defilade.app` 與內附的 `Contents/Frameworks/libgodotsteam.macos.template_release.universal.dylib` 都是 ad-hoc 簽章，沒有 Hardened Runtime，也沒有 entitlements（Demo buildid 27136715 實機檢查）。
- Godot 的 `OS_MacOS::open_dynamic_library` 找 GDExtension 函式庫的順序是：相對路徑 → `Contents/MacOS/<檔名>` → `Contents/Frameworks/<檔名>`，找到檔案就用它，載入失敗也不會再往下找。因此載入器以同一個檔名放在 `Contents/MacOS/`，先被找到；原版留在 `Contents/Frameworks/` 不動。
- `loader/mac/proxy_mac.c` 的 `godotsteam_init` 用 `dladdr` 取得自己的位置，`dlopen` 同一個資料夾上一層 `Frameworks/` 裡的原版並轉呼叫它；之後包裝初始化回呼的做法和 Windows 相同（CORE 清空 Sentry DSN、SCENE 註冊 `autoload_prepend/DefiladeZh`）。macOS 只有 godotsteam 這一個攔截點，Sentry 清得到是因為 `extension_list.cfg` 裡 godotsteam 排在 sentry 前面。原版一定要載得到：載不到就回報初始化失敗（設了 `DEFILADE_ZH_LOADER_LOG` 時另寫日誌），避免遊戲靜默少了 Steam 功能。
- 模組資料放在 `Defilade.app` 旁邊的 `defilade_zh/`（載入器用 `<dylib 資料夾>/../../../defilade_zh` 找）。缺少 `bootstrap.gd` 或 `config.cfg` 設成 `lang = "en"` 時，載入器只轉呼叫原版，不做任何注入。
- 以 `clang -arch arm64 -arch x86_64 -mmacosx-version-min=11.0 -fvisibility=hidden` 編譯、ad-hoc 簽章；`build_mac.sh` 檢查架構、只相依 `libSystem`、只匯出 `godotsteam_init` 與 `defilade_zh_loader_version`、簽章有效。
- 試玩版實機驗證過：新增的 dylib 從 Steam 啟動會被載入、Steam 驗證檔案完整性不會刪除它、帶 `com.apple.quarantine` 也照樣載入；在 App 套件裡加檔案不需要重新簽章遊戲。`scripts/install.sh` 換新檔時寫到暫存檔再 `mv`（新的 inode），因為 Apple Silicon 會記住載入過的檔案簽章，原地覆寫內容會讓下次啟動被系統結束。
- 遊戲若改用 Hardened Runtime 的程式庫驗證（沒有 `disable-library-validation`），ad-hoc 簽章的載入器載不進去，連 Steam 元件都會跟著失敗；改用 Developer ID 簽章或公證時，加檔後系統會不會拒絕開啟還沒實測。`scripts/install.sh` 安裝前先用 `codesign` 檢查，只裝在 ad-hoc 簽章、沒有程式庫驗證的遊戲上；`Contents/Frameworks/` 找不到原版時也不裝，但仍能移除。
- 字型：macOS 版遊戲的系統字型回退找到 `PingFangUI.ttc` 卻載不進來，沒掛字型的中文都是方框。`font_patch.gd` 在 macOS 另外把思源黑體掛到介面字型 Inter 本體（見下方「字型完全分流」）。

---

## 2. 兩層雙語執行期翻譯架構

遊戲本身未啟用 Godot 在地化（`internationalization/locale/translations = []`）。內建 `TextServer` 是 `ICU / HarfBuzz / Graphite (Built-in)`，`FEATURE_BREAK_ITERATORS = true`，但遊戲沒附 ICU 資料檔，`get_support_data()` 是空的，所以 `Label`／`RichTextLabel` 只會在空白處斷行（見下方「ICU 斷行資料」）。大量戰場 HUD、互動教學與懸浮卡直接透過 `Dossier.words()`／`draw_string()` 繪製；同時反編譯實證顯示，遊戲邏輯會拿顯示字串做比較、查表、網路封包、錄影與語音挑選（例如 `DEMO_FRONT.first_locked(row.text)`、`DEMO_FRONT.mode_locked(b.text)`、喊話字串挑語音檔）。

因此原則只有一條：**只在畫到螢幕的那一刻翻譯，遊戲裡的字串常數一條都不改**。執行期分兩層：

| 層級 | `msgctxt` | 適用範圍 | 機制 | 關鍵保證 |
|---|---|---|---|---|
| **控制項** | `ui` | `MenuStyle`、`Button`、`Label`、`RichTextLabel.text`、`OptionButton`、`CheckBox`、`tooltip_text` | 單一自訂 `Translation` 註冊至 `TranslationServer`，由 Godot 的 Control 自動翻譯在顯示時查表 | **不改變 `node.text` 原文**，試玩版鎖定與介面比對邏輯完全不受影響 |
| **自繪文字** | `script`；一詞多義時 `script:<gd 檔>` | 不經 Control 的自繪文字（`Dossier.words`、`draw_string`、`hover_plate`、`ui_guide_*`、`squad_talk`、`speech_bubbles` 等） | 啟動時在玩家本機讀取引擎解密後的 `.gdc`，只處理 `data/sinks.json` 列的檔案：`draw_string`／`draw_string_outline`／`get_string_size` 的文字引數外包成 `TranslationServer.translate(<引數>, "<gdc 路徑>")`，切字與組句函式（`Dossier.fit`、`Dossier.typeset`、`BubbleGlass.sentence` 等，見 `hooks`）開頭插入 `<參數> = TranslationServer.translate(<參數>, "<gdc 路徑>")`。改好的 `.gdc` 打包成 `user://defilade_zh/overlay_<lang>.zip`，以 `load_resource_pack(..., true)` 疊加 | 字串常數、`STRING_NAME`、`NODE_PATH`、識別字一律不改；比較、查表、網路、錄影與語音拿到的仍是英文。原檔雜湊、`patcher.gd` 或 `PATCH_FORMAT` 變動時自動重建。遊戲更新後對不上的繪製呼叫或掛鉤點只跳過那一處（那段文字留英文）；換行函式的掛鉤對不上時，該函式的切字重導向也一起跳過 |

`Assets/Audio/tutorial/tutorial.json` 的旁白字幕不經上述繪製點，仍以 JSON 疊加，改字幕欄位並依中文子句重算字幕分段；分段時間依英文原句的時間按字數比例分配。教官的 `Assets/Audio/tutorial_mission/lines.json` 另以 `coach_<lang>.zip` 疊加，沒有錄音時沿用遊戲自己的時間估算。必須先掛載並自檢腳本，才讀 `FirstBattleLines`，否則正式版會連帶快取尚未翻譯的介面腳本。

原文只抽正式版（試玩版已下架），另以 `Assets/lang/zh_CN.json` 的 `messages` 英文鍵補漏，不採用其中的譯文。`{DIR}=FRONT LEFT` 之類的內部鍵只抽出顯示值 `FRONT LEFT`。

### 查表順序
- Control 自動翻譯（ctx 為空）：`ui` → `script`。
- 自繪（ctx 為畫字的 `.gdc` 路徑）：該檔的逐檔譯文（`script:<gd 檔>`）→ `script` → `ui`。透過遊戲自己的包裝函式（`Dossier.words`、`Dossier.width`）畫的字，ctx 是包裝函式所在的檔；要讓呼叫端的逐檔譯文生效，在 `data/sinks.json` 的 `file_calls` 登記那個檔的包裝呼叫與文字引數位置，呼叫端會先用自己的 ctx 翻，包裝函式裡再查一次時中文查不到、原樣畫出（例：戰壕列的 `FIRE`）。
- 查表只看字、不看出處：任何一條全域譯文（`ui`／`script`）和士兵的姓或名同字，全遊戲叫這名字的人都會被翻掉（v0.5.4 以前 `PRICE` 讓士兵變成「二兵 價格」）。所以遊戲的姓名表列在 `scripts/extract.py` 的 `NAME_CONSTS`，一律不抽取；別處剛好同字的單字用 `DERIVED_TEXTS` 收成那個檔的逐檔譯文。抽取時仍有同字會印 `[WARN]`，不會讓指令失敗，更新遊戲版本後要看一眼輸出。
- 更新說明頁（`patch_notes_view.gdc`）是例外：文字最後交給 Control 顯示，包裝 `_label` 只為了把小標 `NEW` 和「指令配置」的 `NEW` 分開翻，所以這個 ctx 只查逐檔譯文，查不到就留給 Control 自動翻譯。
- 精確查表沒中時，單行長段落先在句尾切開，能完整翻譯才採用，避免短樣板吃掉前後整段教學。其餘再試樣板，順序是：`data/patterns.json` 的手寫樣板、由 `.po` 裡含佔位符的條目自動產生的樣板（`scripts/patterns.py`，排序與 `translator.gd` 相同）、自動樣板的全大寫變體，最後是手寫樣板裡標了 `"last": true` 的通用樣板（例如無線電把兩三句用「, 」接起來的組句）。樣板的 `%s` 片段用同一個 ctx 再查一次；英文複數字尾（`TYRE%s`）在譯文裡直接拿掉。
- 遊戲常把字串 `to_upper()` 後才畫（勝負橫幅的理由、戰役單位名）：建置時每條譯文也登記一份全大寫原文的別名（已有同名大寫條目時不蓋過），自動樣板也產生全大寫變體。
- 遊戲也常把詞句 `to_lower()`、`capitalize()` 或改成句首大寫再畫（`Put down a gunner`、`Tos 1a is in reserve`、戰報計畫標題）：每一層精確查表沒中時再查轉大寫的原文；整串、多行的每一行、樣板的每個 `%s` 片段翻不到時，各自轉大寫再試一次。轉大寫那一趟的 `$tN` 片段翻不到又含英文單字時整條樣板不套，避免畫出遊戲原本沒有的大寫英文。`capitalize()` 會把連字號、數字與駝峰拆開（`TOS-1A` → `Tos 1a`、`MaxxPro` → `Maxx Pro`），建置時另登記這種寫法的大寫別名（`scripts/patterns.py` 的 `godot_capitalize`，有測試對照引擎）。聊天（`chat_box.gdc`）是玩家打的字，不做大小寫回退；製作名單的人名在載入時從遊戲常數（`CreditsPatrons`、`CreditsRoll`）登記成原文。已知限制：其他沒抽取的字串（玩家名、地名）只要不分大小寫等於某個詞條就會被翻（`Shadow` → 影子），遊戲自己把名字轉大寫顯示時本來就會；整句被遊戲改過大小寫時，原樣代入的名字片段會以大寫顯示（`connecting to bob ...` → `正在連線至 BOB……`）。
- 多行文字（HUD 逐行拼出的 RichText）整段都沒中時逐行查，翻到的行換成譯文，其他行保留原文。
- 切段以句尾標點（`. ! ? ; :` 後接空白）為界。試切時樣板中的非空 `$tN` 必須有譯文；一般整句比對仍可保留未翻譯的玩家名等片段。

### 關鍵防護與排版機制
1. **單一 `Translation` 封裝**：Godot 4 `TranslationDomain` 以無序 `HashSet` 儲存多個 `Translation`，因此只註冊一個 `translator.gd` 實例，確保「精確查表 → 樣板」順序固定。
2. **語系鎖定**：`bootstrap.gd` 在啟動與 `NOTIFICATION_TRANSLATION_CHANGED` 後延遲恢復補丁語系。正式版若已載入原生簡中，先用 `Language.use("en")` 卸下原生翻譯、字型與自繪字典，再設定 `zh_TW` 或 `zh_CN`。不呼叫寫偏好的 `choose`，停用補丁就沿用遊戲設定。
3. **退出前註銷防崩潰**：Godot 關閉時會先銷毀 GDScript 執行環境再釋放 `TranslationServer`；`bootstrap.gd` 在 `_exit_tree()` 與 `NOTIFICATION_PREDELETE` 主動呼叫 `TranslationServer.remove_translation()` 避免關閉崩潰。
4. **字型完全分流**：繁體載入 `NotoSansTC[wght].ttf`（台灣字形）、簡體載入 `NotoSansSC[wght].ttf`（中國字形），用 `FontVariation` 掛到 `ThemeDB.fallback_font`、遊戲介面 `MenuStyle` 每種粗細的 `FontVariation`（讀它的 `_fonts` 快取），以及 FPV 無人機 OSD 執行期建立的 `SystemFont` 字型（讀 `FpvPilot.current._font`）；後兩者在每次繪製前同步。粗細照系統字型回退的挑法：拉丁字超過 500 配 700，其餘配 400。`variation_opentype` 的鍵要寫 int tag，寫成 `"wght"` 字串引擎不認，字會停在預設的 Thin 100。macOS 另外掛到 Inter 本體（用原始路徑 `res://Assets/UI/fonts/Inter.woff2` 載入才是介面用的同一份），補同步之前的空檔。遊戲改版讀不到這些變數時，Windows 退回系統字型（微軟正黑體／雅黑），macOS 介面退回 Inter 本體那一份，FPV OSD 的中文會變方框。
5. **ICU 斷行資料**：發布包附上 Godot 4.7.1-stable 的 `thirdparty/icu4c/icudt_godot.dat`（版本與遊戲引擎相同，建置時核對 SHA-256）。中文模式下，`bootstrap.gd` 在 `_init` 讀完設定後、掛疊加包之前呼叫 `TextServer.load_support_data()`。必須在任何文字排版之前載入：實測先排過一次版再載入，之後的排版仍只在空白斷行。載入後 `Label`／`RichTextLabel` 的中文依 Unicode 斷行規則逐字斷行，「，」「。」不會落到行首。
6. **自繪介面 CJK 避頭尾換行**：單行與多行的繪製、量測呼叫見 `data/sinks.json` 的 `calls`。教學、戰報、熱鍵等介面另用 `split(" ")` 手動斷行。`patcher.gd` 只在 `hooks` 標為 `#w` 的函式本體裡把 `split(" ")` 改成 `split("\u200b")`、串接用的 `" "` 改成 `""`，並在函式開頭以 `<gdc 路徑>#w` 掛鉤；掛鉤找不到時整個函式不改。`translator.gd` 翻譯後在合法斷行點（英文單字、數字與佔位符不拆、遵守中文避頭尾）插入 U+200B，英文原文也在空白後斷，所以沒翻到的字串排版和原版相近。
7. **Sentry 阻斷實證**：反編譯 `scripts/core/sentry_report.gdc` 確認 `SentryReport._begin()` 於 `ProjectSettings` 的 `sentry/options/dsn` 為空字串時直接返回，不會啟動 SDK 或建立 `SentryReport` 節點；實機 `--headless` 注入後確認無 `[report] on: anonymous` 輸出且未產生新的本機工作階段檔。
8. **修補自檢**：遊戲更新後，修補過的腳本可能編不過。兩道防護：
   - 修補時：掛鉤只套在沒標型別或標 `String`／`StringName` 的參數上，型別不合就略過該掛鉤（`patcher.gd` 與 `gdc_const.py` 同一套判斷）。
   - 掛上疊加包後：`patcher.gd` 立刻用遊戲自己的路徑（`res://…/x.gd`）逐一載入修補過的腳本。主場景緊接著也會載入它們，所以只是提前，進主選單的時間不變。
   - 有檔編不過時，引用它的其他腳本雖然編譯成功，static 初值卻都沒跑，引擎也不會補跑，這次開機已經不能用。所以把這些檔記進 `overlay_<lang>.json` 的 `excluded`，跳出提示後結束遊戲；下次開機重建疊加包時不修補它們，其他檔照常翻譯。修補規則或遊戲檔一變，`excluded` 就清空重驗。
9. **主選單署名**：`credit.gd` 在主選單首頁頁腳第 3 行顯示「中文化 <VERSION> · Minidoracat」與「翻譯回報」（GitHub 選模板頁）、「Discord 社群」兩個連結；簡中在兩者之間多一個「B站反馈」（教學影片頁，中國大陸連不上 GitHub 與 Discord）。它掛成遊戲版本列 `TesterMenu._mark` 的子節點，位置、開機淡入、被「更新說明」蓋住、進對局釋放都跟著版本列；只在 `_main_page` 可見、而且第 3 行放得進畫面時顯示。偵測用 `SceneTree.node_added` 比對腳本的 `get_global_name()`，不寫遊戲的 class_name（bootstrap 的 preload 鏈在疊加包掛上前編譯，引用 class_name 會讓遊戲腳本以原版進快取）。連結設 `FOCUS_NONE`，不搶選單的方向鍵與 Enter；左鍵用 `OS.shell_open` 開瀏覽器，開不起來或按右鍵就複製網址。讀不到 `_mark`／`_main_page` 時不顯示，`scripts/game_watch.py` 的 `GAME_VARS` 會報。
10. **新版提示**：`update.gd`（`HTTPRequest`）在第一次進主選單 2 秒後送 `GET …/releases/latest`，不跟轉址（`max_redirects = 0`）、不讀內文，從 `Location` 的 `/releases/tag/` 後面取 tag（鏡像回的是相對網址，同一個寫法讀得出來）。繁中只問 `https://github.com/Minidoracat/Defilade_zh/releases/latest`；簡中依序問第 4 節的兩個鏡像再問 GitHub，查不到 tag 才在 `request_completed` 裡接著問下一個。不用 GitHub API，因為每個 IP 每小時 60 次的額度和安裝指令共用。tag 要整串符合 `vX.Y.Z` 才採用，只拿來比較和顯示；複製的指令和開的網址用回應 tag 的那個來源（玩家連得到的），但只從程式常數裡取：鏡像回的用那個鏡像，GitHub 回的用 GitHub。不能一進主選單就送：`HTTPRequest` 的逾時計時器不受時間倍率影響，開機那幾幀的 process step 超過 10 秒，請求會立刻逾時。都查不到就什麼都不顯示；`-dev` 版與 headless 不查（探針用 `DEFILADE_ZH_UPDATE_URL` 指定第一個要問的網址）。比目前新、而且不是 `user://defilade_zh/update_skip` 記的 tag 時，在選單根節點（`_mark` 的父節點）右上角加一張卡，只在 `_main_page` 可見時顯示；位置避開左側選單與右下的「更新說明」面板，不必讀其他遊戲變數。「關閉」只關這次開遊戲，「這版不再提醒」寫入 `update_skip`。`config.cfg` 的 `check_update = false`、或 config 讀不到（不在或寫錯）時，bootstrap 不建這個節點。`build.py --nexus` 出的 Nexus Mods 版不含 `update.gd`（Nexus 的 File Submission Guidelines 不允許自動檢查更新這類連網），其他 `.gd` 出現網路類別就中止打包；bootstrap 用 `FileAccess.file_exists` 判斷，不 preload。

## 3. 遊戲更新監測

遊戲更新可能帶來新的原文（要補譯），也可能讓修補器或載入器失效（要改程式）。監測分兩段，issue 一律由 GitHub Actions 開：

- **偵測**（`.github/workflows/game-watch.yml`，每 30 分鐘）：從 api.steamcmd.net 讀 Steam 公開分支的 buildid，失敗時改用 steamcmd 匿名登入。比 `data/game_builds.json` 記的已支援 build 新，就開「遊戲更新」issue。
- **分析**（`scripts/game_watch.py`，維護者電腦上的工作排程）：等本機 Steam 更新完（appmanifest 的 `StateFlags` 為 4）、遊戲沒在跑，才傾印、反編譯、抽取，再和已支援 build 的分析結果比對。遊戲目錄已裝中文化時原地使用，不寫任何檔；自檢開機時把 `user://` 改到暫存資料夾，不碰玩家的快取與設定。分析結果交給同一個 workflow：需要補譯開「補譯」issue，需要改程式開「程式」issue，兩者都連回「遊戲更新」issue；都不需要就在「遊戲更新」issue 留言後關閉。同一個 build 連續分析失敗 3 次時，把失敗原因當成「程式」issue 送出；修好後重新分析，結果不同就在原 issue 留言（關閉的重開），不再需要的那類留言後關閉。同一份結果重送不會有任何動作。

| 類別 | 檢查 |
|---|---|
| 補譯 | 新增原文（相對 repo 的 pot）、extract 分不出的新字串、抽取規則沒涵蓋的新腳本 |
| 程式 | 遊戲引擎版本（ICU 斷行資料要同版）、`.gdc` 格式、切字函式掛鉤、要修補的檔案清單、抽不到原文的來源檔（資料檔格式變了時 extract 會靜默回空）、新的 `split(" ")` 自繪換行函式、修補器沒處理的文字繪製 API、掛上中文化後的腳本自檢 |

**不能隨便開遊戲的電腦**：同一個 Steam 帳號在兩台電腦同時開遊戲，另一台會被登出。家目錄放 `.config/defilade-zh/launch.json`，`dump.py`、`dev_game.py probe`、`game_watch.py` 就會先看它：`{"deny": "原因"}` 一律不開；`{"lease": "<排隊狀態檔>"}` 要排到名額才開，登記的名稱要帶 Defilade。沒有這個檔就不限制。被擋下時監測不算失敗，在 `temp/watch/<appid>/<buildid>/waiting.json` 和 `watch.log` 記成「還沒分析」，等能開的那一輪補做；比已支援版本新的 build 會同時觸發一次 workflow 的偵測（`source=steamcmd`），請它馬上查 Steam 並開「遊戲更新」issue；觸發失敗就下一輪再試，觸發成功之後那次偵測有沒有跑完要看 GitHub Actions。不靠 workflow 自己的排程，因為它寫每 30 分鐘、實際間隔中位 6.1 小時、最長 11.1 小時（最近 60 次，2026-12-31 查）。

**補跑「還沒分析」的 build**：在排得到名額的電腦（下面叫測試機）跑完整個分析，把結果傳回原本的電腦，排程會接著送出報告。指令都在 Git Bash 執行。不開遊戲的部分 2026-12-31 都試過：打包、解開、沒名額時擋下、反編譯到比對、收回結果、排程讀到後送出（用現成的傾印代替，送出沒有真的寄）。**第 3 步裡開遊戲的傾印和自檢還沒在測試機實跑過。**

1. 原本的電腦，在 repo 根目錄打包。舊版只需要兩個小檔就能比對：

   ```bash
   TEST=<測試機的 Tailscale 名稱>; W=temp/watch/5246700
   ls $W/*/waiting.json                                  # 還沒分析的 build
   BASE=$(jq -r '."5246700".buildid' data/game_builds.json | tr -d '\r')
   { git ls-files; printf '%s\n' tools/gdre dist/hid.dll $W/$BASE/facts.json $W/$BASE/audit.tsv; } | tar czf temp/dzh-watch.tgz -T -
   "/c/Program Files/Tailscale/tailscale.exe" file cp temp/dzh-watch.tgz $TEST:
   ```

2. 測試機，解開後先不排隊跑一次，確認環境沒問題。要看到「還沒排到名額」，遊戲不會開：

   ```bash
   mkdir -p ~/dzh-watch && tar xzf ~/Downloads/dzh-watch.tgz -C ~/dzh-watch && cd ~/dzh-watch
   uv run scripts/game_watch.py run --no-post
   ls temp/watch/5246700/*/waiting.json                  # 要和第 1 步是同一個 build，不同就等 Steam 更新完
   ```

3. 測試機，登記排隊，輪到就自動跑。`--minutes 25`：傾印最多 10 分鐘、自檢最多 3 分鐘，其餘是反編譯、抽取和比對（平常整個約 5 分鐘）。`--why` 一定要有 Defilade，不然會被擋下：

   ```bash
   cd ~/dzh-watch; T=<排隊工具的路徑>
   python3.13 $T detach --log occupy.log -- python3.13 $T occupy --why "Defilade：遊戲更新補分析" --minutes 25 -- uv run scripts/game_watch.py run --no-post
   tail -5 occupy.log                                    # 看排到第幾、跑完沒
   ```

   結果在 `~/dzh-watch/temp/watch/5246700/<buildid>/`。有 `result.json` 才算成功；只有 `error.json` 就是失敗，原因寫在裡面，處理後重做這一步。

4. 測試機把結果傳回去，原本的電腦收下來：

   ```bash
   # 測試機
   cd ~/dzh-watch; B=<buildid>; BACK=<原本電腦的 Tailscale 名稱>
   ls temp/watch/5246700/$B/result.json && tar czf dzh-watch-$B.tgz -C temp/watch/5246700 $B
   "/c/Program Files/Tailscale/tailscale.exe" file cp dzh-watch-$B.tgz $BACK:
   # 原本的電腦，在 repo 根目錄
   B=<buildid>; tar xzf ~/Downloads/dzh-watch-$B.tgz -C temp/watch/5246700 && rm -f temp/watch/5246700/$B/waiting.json
   ```

5. 確認補完：15 分鐘內排程會讀到結果並送出報告，`temp/watch/watch.log` 出現「已送出報告」，`result.json` 的 `posted` 變成 `true`。急著要就在原本的電腦跑 `uv run scripts/game_watch.py run`，有現成的結果就不會開遊戲。最後刪掉測試機的 `~/dzh-watch` 和兩邊 `Downloads` 裡的 `dzh-watch*.tgz`。

公開的 issue 只列檔名、函式名與數量，不放原文全文與反編譯內容；完整報告留在維護者本機。發版時把 `data/game_builds.json` 的 buildid 更新成這次支援的版本。

## 4. 安裝指令與鏡像

GitHub 的一行指令仍讀 main 根目錄的 `install.ps1`、`install.sh`。啟動器每次向 GitHub Contents API 要求 `scripts/` 下的同名檔（`ref=main`、時間戳記及 `Accept: application/vnd.github.raw+json`），確認下載完成、檔尾標記相符才把參數和鍵盤輸入交給它。標記只用來攔截截斷或拿錯檔案，不是數位簽章。更新選單只改 `scripts/` 的完整腳本，保留鏡像設定行與檔尾標記；新增 Windows 參數要同步更新啟動器的 `param`。

Raw 可能忽略時間戳記，首次切換或修改啟動器仍要等根目錄的快取到期。啟動器和鏡像都只在 API 回 403 或 429 時改抓 Raw 的完整腳本，可能看到上游快取的舊選單。GitHub 未登入的 REST API 限額是每個來源 IP 每小時 60 次，Windows 查補丁版號也使用同一額度。其他下載錯誤或內容不完整時中止，不沿用上次的腳本。

中國大陸常連不上 `raw.githubusercontent.com` 與 `github.com`（2026-12-10 三家寬頻 11 個節點：raw 5/11、中國移動 0/4；github.com 6/11；`api.github.com` 11/11）。`mirror/_worker.js` 部署成 Cloudflare Pages 專案 `defilade-zh`，同一份程式有兩個網址：`https://defilade.minidoracat.com`（自訂網域，對外公布）與 `https://defilade-zh.pages.dev`（備用：自訂網域在福州聯通被重置連線，pages.dev 可以）。

| 路徑 | 行為 |
|---|---|
| `/install.ps1`、`/install.sh` | Worker 直接取 `main/scripts/` 的完整腳本，向上游請求及回給玩家都設 `no-store`。把空的 `$Mirror = ""`／`MIRROR=""` 換成請求的網域，缺設定行或檔尾標記回 502 |
| `/releases/latest` | 問 GitHub，回 302 到相對的 `/releases/tag/<tag>`，每個網域、資料中心分別快取 30 秒；失敗不快取 |
| `/releases/tag/<tag>` | 小下載頁，不連上游（`install.sh` 跟轉址到這裡要回 200） |
| `/releases/download/<tag>/<檔名>` | 只收同一個 tag 的 `Defilade_zh-(win64\|macos)-<tag>.zip` 與 `SHA256SUMS.txt`，串流轉發、不快取 |
| 其他 | 404，不連上游；GET／HEAD 以外 405 |

- GitHub Releases 仍是補丁的唯一來源。GitHub 指令只連 GitHub。鏡像指令直接取得整份安裝工具，不需連 GitHub Raw；下載補丁先用同一鏡像，失敗（含 SHA-256 不符）再回 GitHub。`--repo`／`-Repo` 改成別的 repo 時不用鏡像。`update.gd` 只有簡中問鏡像（見第 2 節第 10 點）。
- 信任範圍：鏡像和 SHA256SUMS.txt 同一個來源，SHA-256 只防傳輸損壞，不防鏡像被換掉；能部署 Pages 專案的 Cloudflare token 等於能改所有走鏡像的人收到的腳本，不放進 GitHub Secrets，改 `_worker.js` 由維護者手動部署。
- 額度：Workers 免費方案每天 10 萬次請求（整個 Cloudflare 帳號共用），超過回 Error 1027，用戶端會退回 GitHub。一次安裝約 4 次請求，簡中每次開遊戲 1 次。
- 換網域要改：`update.gd` 的 `_MIRRORS`、`scripts/mirror_watch.py` 的 `MIRRORS`、`loader/mac/INSTALL.txt`、`README.md`、`.github/workflows/release.yml` 的發布說明（安裝腳本由 Worker 填網域，不用改）。已發出去的 `update.gd` 與 `INSTALL.txt` 要等下一版才換掉。改安裝腳本時保留鏡像那一行，鏡像才送得出去（`tests/mirror_test.mjs` 測 Worker 的替換）。
- 首次切換要分兩次推 main。舊 Worker 讀根目錄，直接把根目錄換成啟動器會因缺鏡像設定行而回 502。
  1. 先推 `scripts/install.ps1`、`scripts/install.sh`、`mirror/_worker.js` 與 `tests/mirror_test.mjs`，保留根目錄的舊腳本。確認 Contents API 與 Raw 兩個來源都已回 200、檔尾標記正確，再往下做。
  2. 確認 Pages 的相容日期至少為 `2024-11-11`（支援 `cache: "no-store"`），再由維護者用 Pages 編輯權限部署：`npx wrangler pages deploy mirror --project-name defilade-zh --branch main`。
  3. 在兩個鏡像網域驗證 `/install.ps1`、`/install.sh` 都回 `Cache-Control: no-store`，內容與 `git show origin/main:scripts/<檔名>` 只差鏡像設定行；`/releases/latest` 回 302 且 `max-age=30`。通過後才推根目錄啟動器及其餘變更。若要回復舊 Worker，先還原根目錄的完整腳本並確認 Raw 已更新。
- 不要刪 Pages 專案 `defilade-zh`、不要讓 `minidoracat.com` 過期：已發出去的 `update.gd` 與 `INSTALL.txt` 會一直指向這兩個名字，別人拿到名字就能對舊版玩家送安裝指令。zone 開 Bot Fight Mode 或 Under Attack 會擋 `curl`、`irm` 與遊戲內的請求。
- 監測：`game-watch.yml` 每 30 分鐘跑 `scripts/mirror_watch.py`，兩個網域的 `install.ps1`、`install.sh` 要回 200 且帶自己網域的鏡像那一行，`/releases/latest` 要回 302 到 `vX.Y.Z`。失敗時一分鐘後重查，兩次都壞才開 `mirror-down` issue（已開著就不再開），恢復後自動留言關閉。只從 GitHub Actions 的機器連，量不到中國境內連不連得上。
