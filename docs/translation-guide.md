# 翻譯指南（唯一規則來源）

本文件是 Defilade_zh 全部翻譯、術語與審查規則的唯一來源；能以程式驗證的規則均同步實作於 `scripts/verify.py`。修改 `data/` 或 `glossary/` 前請先閱讀本檔。

---

## 1. 檔案結構與編碼

所有文字檔一律為 **UTF-8 無 BOM、LF 換行**：

- `data/defilade.pot`：由 `scripts/extract.py` 從遊戲原文自動產出的共用範本（勿手動改寫）。
- `data/zh_TW.po`：**台灣繁體中文**譯文（唯一真相來源）。
- `data/zh_CN.po`：**中國簡體中文**譯文（唯一真相來源）。
- `data/patterns.json`：手寫的正則樣板，每條規則須同時包含 `replace_zh_TW`、`replace_zh_CN` 與正反測資。`replace` 裡 `$N` 代入第 N 組原文，`$tN` 把第 N 組再翻一次（翻不到用原文；遊戲 `.to_lower()`、`.capitalize()` 過的詞會自動轉大寫再查，例如 `building a medium mission`），`$TN` 也再翻一次但翻不到就整條不套。`"last": true` 的樣板排在自動樣板之後，只在具體模板都沒中時才試。一般含佔位符的條目（`%d MEN LOW`、`%d TYRE%s BLOWN`、`{NAME} IS DOWN`）不必手寫：`scripts/patterns.py` 在建置與驗證時從 `.po` 自動產生樣板，`verify.py` 會確認每條自動樣板都命中自己、沒有被別條搶先。
- `data/sinks.json`：自繪文字的翻譯點（繪製呼叫、逐檔呼叫、切字函式掛鉤、要修補的 `.gdc` 清單），清單由 `scripts/extract.py` 掃描更新。
- `glossary/terms.tsv`：雙欄軍事與介面術語表（`en | zh_TW | zh_CN | status | note`）。
- `glossary/locale.tsv`：兩岸用語隔離與防誤用檢查表（`lang | banned | suggest | allow_if_contains | note`）。

`msgctxt` 只允許三種值：
- `ui`：Godot Control 的文字（`Button`、`Label` 等），由 `TranslationServer` 在顯示時翻譯。
- `script`：遊戲自繪的文字，在畫到螢幕時翻譯。遊戲邏輯拿到的永遠是英文原文，所以「這個字串會不會被拿去比較」不必再考慮。
- `script:<gd 檔>`：一詞多義的逐檔譯文。同一個英文在某個檔裡意思不同時用（例：`OVER` 全域譯「已結束」，`script:scripts/weapons/scope_view.gd` 譯「偏上」；`FIRE` 全域譯「開火」，戰壕列 `script:scripts/ui/trench_bar.gd` 譯「射擊壕」），在 `scripts/extract.py` 的 `SPLIT_CTX` 登記後重新抽取。只在那個檔自己畫字時生效（`verify.py` 會檢查檔案在 `data/sinks.json` 的 `files` 裡）；那個檔透過遊戲的包裝函式（例：`Dossier.words`）畫字時，要在 `file_calls` 登記包裝函式與文字引數位置。登記的檔裡所有同名呼叫都會被包（只比函式名，不看是誰的方法），登記前確認每個同名呼叫的那個位置都是文字；量寬和畫字的包裝要一起登記（`width` 與 `words`），只登記一個會量一種字、畫另一種字。同一個翻譯點畫出的兩種意思分不開，只能選中性譯法。

---

## 2. 繁簡獨立翻譯鐵則（嚴禁簡繁直轉）

- **繁體中文（`zh_TW`）**：採用台灣軍事慣用語、台灣軟體介面習慣與繁體標準字形。
- **簡體中文（`zh_CN`）**：採用中國軍事慣用語、中國軟體介面習慣與簡體標準字形。
- **嚴禁使用 OpenCC 或其他自動簡繁轉換工具**從一版直轉另一版，也不要讓模型先翻一種語言再改寫成另一種。兩版皆須直接對照英文原文與 `glossary/terms.tsv` 各自獨立翻譯。
- **引號**：`zh_TW` 用「」『』，`zh_CN` 用“”‘’。
- **單位**：`zh_TW` 用公尺、公厘，`zh_CN` 用米、毫米。

哪些規則有程式把關：

| 規則 | 檢查 |
|---|---|
| 新字串與 fuzzy 條目要有三個模型的譯文 | `translate_batch.py diff`：任一模型缺譯時標 `MISSING`、結束碼 1。`translate_batch.py merge`：新譯文缺三模型候選欄就整批不寫檔 |
| 程式、安裝腳本、CI 與依賴不能用簡繁轉換工具 | `verify.py` 的 `[簡繁轉換工具]` |
| 兩岸用語、引號、單位、字形 | `verify.py` 的 `[兩岸用語/…]`（規則在 `glossary/locale.tsv`，`banned` 以 `re:` 開頭的是正規表示式；`data/patterns.json` 的樣板文字也查） |
| 前後空白與換行數和原文相同 | `verify.py` 的 `[空白換行/…]` |
| 模型先翻一種語言再改寫成另一種；直接手改 `.po` 新增譯文；手填候選欄，或用同一個模型產出三份候選；`data/patterns.json` 手寫樣板是否經三模型；`install.ps1`、`install.sh`、`mod/*.gd` 裡手寫的中文訊息（不經 `.po`） | 無檢查，靠判斷 |

常見對照範例：

| 英文 | 台灣繁體（`zh_TW`） | 中國簡體（`zh_CN`） |
|---|---|---|
| Tank | 戰車 | 坦克 |
| ATGM | 反戰車飛彈 | 反坦克导弹 |
| Laser | 雷射 | 激光 |
| Mortar | 迫擊砲 | 迫击炮 |
| Settings / Options | 設定／選項 | 设置／选项 |
| Resolution | 解析度 | 分辨率 |
| Default | 預設 | 默认 |
| Fullscreen | 全螢幕 | 全屏 |
| Loading | 載入中 | 加载中 |
| Video | 視訊 | 视频 |
| Frame rate | 影格率 | 帧率 |
| Bradley | 布萊德雷 | 布雷德利 |
| Stryker | 史崔克 | 斯特赖克 |

---

## 3. 軍事用語與格式規範

1. **武器型號與常用軍語縮寫**：
   - 載具具體型號（如 `Leopard 2A4`、`T-72`、`T-90`、`BMP-2`、`BTR-80`、`MT-LB`）原則保留英文型號或依術語表規範。
   - 短版面空間不足處（如 HUD 懸浮卡欄位）可保留通用縮寫（`IED`、`RPG`、`FPS`、`VSync`、`MSAA`）避免爆框。
2. **佔位符不可遺漏或改序**：
   - 原文中的 `%s`、`%d`、`%02d`、`%.1f`、`%%`、`{name}` 等必須與譯文完全一致（`scripts/verify.py` 強制檢查）。
3. **BBCode 標籤不可翻譯**：
   - `[b]`、`[color=#...]`、`[url]` 等標籤名稱與開關配對須與原文一致。
4. **語氣與簡潔度**：
   - 戰術按鈕與狀態提示（`UNDER FIRE`、`OUT OF AMMUNITION`、`NEEDS A MEDIC`）以精煉、俐落的軍事口令風格撰寫，不加冗餘口語贅字。
   - 短按鈕與懸浮卡欄位優先控制視覺寬度，避免超過英文原文寬度 65%（超過時 `verify.py` 會記進 `temp/wide.tsv` 供實機核對）。
5. **不翻譯的對象**：
   - 遊戲品牌名 `Defilade`、製作公司 `RBGames`、玩家名稱、贊助者名單、士兵與將領的姓名（西式、俄式、叛軍，包含俘虜審訊時報的名字；綽號如 `GHOST` 照翻）、聊天室訊息、命令列旗標（`--...`）。
6. **互動教學按鍵欄（`ui_guide_*`）與自繪換行規範**：
   - 遊戲內 `ui_guide.gd` 的 `_is_keys()` 用英文原文判斷動作欄要不要畫成鍵盤按鍵方框（不含 `CLICK/DRAG/WHEEL/PAN` 且每段字數 `<= 3`）；翻譯在繪製時才套用，所以譯文長短不影響畫不畫方框。鍵盤熱鍵（`ESC`、`TAB`、`W A S D`、`F11`）維持英文大寫，滑鼠動作（`CLICK`、`DRAG`、`WHEEL`、`PAN`）照一般譯法（如「滑鼠點擊」、「按住拖曳」）。
   - 4 處自繪換行介面（`ui_guide`、`coach`、`report_guide`、`command_wheel`）在執行期翻譯時自動插入 U+200B 避頭尾斷行點，譯文保持自然連續中文即可，切勿為換行手動插入多餘空白或換行符。
7. **複數字尾與片段**：
   - `%d TYRE%s BLOWN` 這類緊貼英文單字的 `%s` 是複數字尾，譯文照樣保留 `%s`（`verify.py` 檢查佔位符一致），自動樣板執行時會把它拿掉。
   - 名稱表、方向、地點等片段（`ON THE ROOF`、`TO THE RAILHEAD`）會在執行時被套進別的句子，譯成能直接接進句子的短語。

---

## 4. 三模型逐行翻譯與校對流程

**Astra 固定使用 GPT-6.3 Astra**。全量翻譯、改版補譯、退回重翻和匿名裁定都適用。初譯和裁定共用 `scripts/translate_batch.py` 的 `ASTRA_MODEL`，不要從舊批次複製模型參數，也不要用可能變動的角色別名。

`translate_batch.py` 只處理 TSV，不會呼叫模型。派工時用 `uv run python -c "from scripts.translate_batch import ASTRA_MODEL; print(ASTRA_MODEL)"` 取得完整模型 ID，明確指定給執行器。每批交給下一步前，核對執行紀錄中的實際模型 ID；若不符、無法確認或指定模型不可用，停止該批，不改用其他版本。恢復後用指定模型重跑受影響的步驟。TSV 的 `astra` 欄名不能證明模型版本。

1. **傾印與抽取**：
   - 執行 `uv run scripts/dump.py` 與 `uv run scripts/extract.py` 產出最新 `data/defilade.pot` 並同步至 `data/zh_TW.po`、`data/zh_CN.po`。
2. **分批匯出**：
   - 執行 `uv run scripts/translate_batch.py export --batch-size 120 --out temp/batches`，每批自動帶入腳本來源位置與命中的雙欄術語。
3. **三模型獨立逐行翻譯**：
   - 同一批次分別交給 **Opus 5.5**、**Neon**、**Astra**，各自依本指南與 `glossary/terms.tsv` 填寫 `zh_TW` 與 `zh_CN`，互不參考初稿。每列附上字串在遊戲腳本中的出處，譯者依語境判斷它是按鈕、句子片段還是拼接用的詞。
   - 不是給玩家看的字串（鍵值、色碼、檔名、除錯輸出）照抄原文；msgstr 與 msgid 相同時執行期不會替換，畫面照舊顯示原文。
   - 每份譯文交裁定前先過機械檢查：佔位符種類與順序、`{name}`、BBCode、換行數、前後空白必須和原文相同，並套用 `glossary/locale.tsv` 的禁用詞。不過就退回重翻。repo 沒有附這一步的工具，照 `verify.py` 的規則自行檢查；merge 後 `verify.py` 會用同一組規則再查一次。
4. **交叉比對與裁定**：
   - 執行 `uv run scripts/translate_batch.py diff --opus ... --neon ... --astra ... --out temp/batches/batch_NNN_diff.tsv`。任一模型漏翻的列標 `MISSING`、指令結束碼 1：缺的模型補翻後重跑 diff，不交裁定。
   - 三份一致的格子，diff 已經填進定案欄 `zh_TW`／`zh_CN`。有歧異時，先隱去模型名稱並隨機打亂候選順序，再另開不含初譯紀錄的 Astra 對話選譯或改寫。不要直接交出含模型欄名的 diff 檔，以免暴露候選來源。改寫的譯文同樣要過機械檢查，再將裁定結果填進定案欄空格。
5. **全域一致性檢查**：
   - 說明文字引用的介面名稱（原文裡的大寫詞組，例如 `TRAIN MEDEVAC`、`SANDBOX`）必須和該按鈕或頁面的譯名相同。
   - 執行時會拼接的句子（`+`、`%` 格式化、陣列挑詞再組句），要把片段的譯文實際組出幾種句子來讀，修正語序、量詞重複與多餘空白。
   - 這一步的修正放在另一個 TSV（欄位 `ctx`、`en`、`zh_TW`、`zh_CN`），最後一個 merge，重新 merge diff 檔時才不會被蓋掉。修正 TSV 只能改已經翻好的條目，空白或 fuzzy 的條目 merge 會拒收。
6. **回寫與品質閘門**：
   - 執行 `uv run scripts/translate_batch.py merge <diff 檔…> <一致性修正 TSV>` 回寫 `.po`。只要有一格新譯文缺三個模型的候選，整次 merge 都不寫檔。
   - 執行 `uv run scripts/verify.py` 與 `uv run pytest`，修至 0 FAIL。
7. **雙語實機截圖驗收**：
   - 執行 `uv run scripts/build.py` 後，於實機分別以 `zh_TW` 與 `zh_CN` 檢視主選單、設定頁、HUD 與戰場懸浮卡截圖，確認字形、基線與排版均無截斷或溢框。
