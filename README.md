# Dreamer：文字 RPG 引擎

引擎（`engine/`）管規則，題材包（`genres/`）管內容，Claude Code 管敘事。需要 Python 3.11 以上，不需安裝其他套件。

## 怎麼玩

**搭配 Claude Code（建議）**：在本專案開啟 Claude Code，說「開一局武俠」或「續玩〈存檔名〉」。

也可以給一段話，例如「一個被逐出師門的廚師，在沙漠尋找失落的水源」，請 Claude Code 生成新的題材包。

**網頁介面**（在自己的電腦上執行）：`python3 -m engine ui`，再用瀏覽器開 http://127.0.0.1:8765 。
畫面用的是引擎的制式文字，不含 Claude 的敘事。兩邊讀同一份存檔；在 Claude Code 推進時，畫面會自動更新。

**只用指令列**（制式文字，自由輸入只做關鍵字比對）：

```
python3 -m engine genres
python3 -m engine new 我的存檔 wuxia --name 阿寒
python3 -m engine play 我的存檔
```

`play` 模式可輸入 1–3、任何想做的事、`狀態`、`使用 金創藥`、`指認 人名`、`離開`。其他指令見 `python3 -m engine -h`。

每局 4 章、共 20 回合。第 15 回合結束後可以提前指認；20 回合用完則必須指認或放棄。

## 手機與電腦共用的網頁版

網頁版是 claude.ai 上的 artifact，引擎在瀏覽器裡執行，和本機版是同一份 Python 程式。

- **登入與同步**：用 claude.ai 帳號登入，存檔放在該帳號的私人空間，每一步都會存檔並同步到其他裝置。同一份存檔被另一台裝置使用時，會先擋下較慢的那一台。
- **Claude 敘事**：使用玩家自己的 Claude 方案額度，不需要 API 金鑰。Claude 只描寫引擎已判定的結果，並把自由輸入對應到行動；用不了時改顯示簡短版，遊戲照常。
- **續寫章節**：開放世界每章開頭可以請 Claude 依玩家走向寫下一章，引擎檢查過才收下；不合格會請 Claude 修正一次，再不行就維持原章節。
- **限制**：需要網路；Claude 手機 App 內不能使用 Claude 敘事，請改用手機瀏覽器。網頁版不會讀寫本機的 `saves/`。

更新步驟：`npm pack pyodide@314.0.8` 並解開，執行 `python3 tools/build_web.py <解開的 package 資料夾>` 產生 `dist/`，再請 Claude 更新 artifact（需宣告 `db`、`user`、`sample`）。
端對端測試：`node tests/e2e/web.mjs`。

## 兩種故事類型

| `story` | 適合 | 行為 |
|---|---|---|
| `open` 開放世界 | 武俠、奇幻、冒險（例：`jianghu`） | 每章結束後可用 `expand` 加寫下一章；不加寫就照原章節走 |
| `scripted` 完整劇本 | 推理、偵探、懸疑 | 開局前必須完整，引擎拒絕加寫，並額外檢查可解性 |

`open` 的題材可以不設隱藏設定：`secrets.toml` 不填候選，就沒有線索與指認，玩家完成 `guess_from_turn` 回合後可用 `guess <存檔名> none` 隨時收尾。

隱藏設定在開局封存。開局時整份題材包也會存進存檔，之後改題材包不影響進行中的局。

類型由題材包作者填寫；引擎不懂題材，不會判斷你填得對不對。

## 存檔

| 檔案 | 內容 |
|---|---|
| `state.json` | 目前狀態，附校驗碼 |
| `secret.sealed` | 開局抽定的隱藏設定，之後不再寫入 |
| `script.json` | 開局當下的題材包，之後不再寫入 |
| `log.jsonl` | 每回合的行動、擲骰與變化 |
| `summary.md` | 各章摘要，引擎自動產生 |

狀態、隱藏設定或回合紀錄被手動更改，引擎會拒絕載入。擲骰在開局就已決定，重新載入不能重骰。

**限制**：封存與校驗用來防止不小心看到、以及事後修改，不是加密。有心人讀得懂程式就解得開。`.claude/settings.json` 的封鎖也不保證擋住所有 shell 指令。

雲端工作階段會被回收，請把 `saves/` 提交並推送，進度才會保留。

## 新增題材包

複製一個現有資料夾並改名，引擎會自動找到它，不必改程式。

| 檔案 | 用途 |
|---|---|
| `genre.toml` | 名稱、開場、每章回合數、標籤用語、每回合固定效果 |
| `stats.toml` | 數值的初始值與上下限；`on_min` 是見底的後果 |
| `checks.toml` | 骰式、難度、成敗等級、NPC 拒絕規則 |
| `content.toml` | NPC、物品、地點、章節、行動、事件、結局 |
| `secrets.toml` | 隱藏設定候選，以及依答案變化的線索 |
| `rules.md`、`style.md` | 給主持人看的專屬規則與文風 |

- `mode = "over"`：骰值＋數值要達到難度；`mode = "under"`：骰值要低於或等於數值＋修正。
- 行動：`once` 成功後不再出現；`free` 只供自由輸入；`ask` 是要求的輕重，越高越容易被拒；`min_trust` 是信任門檻；`each_npc` 會替每位 NPC 各產生一個。
- 效果：`stat`、`item`、`trust`（`"*"` 代表該行動的 NPC）、`flag`、`clue`、`fact`。數量可寫整數或骰式。
- 條件（`when`）：`chapter_min`、`chapter_max`、`flags`、`no_flags`、`items`、`clues`、`facts`、`min_stats`、`max_stats`、`min_clues`、`guess`，以及 `here`、`not_here`（目前所在地點）。
- 地點：行動的 `at` 是做了之後人在哪裡；要限定「在當地才能做」，用 `when = { here = ["代號"] }`。NPC 可填 `home`，`each_npc` 的行動可用 `{home}` 代入。

載入時會檢查引用是否存在、是否保證有 3 個選項、謎題是否有解。`python3 -m engine check <名稱>` 會再模擬 300 局，檢查線索拿不拿得到、是否太難或太簡單。
