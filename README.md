# Dreamer：文字 RPG 引擎

引擎（`engine/`）管規則，題材包（`genres/`）管內容，Claude Code 管敘事。需要 Python 3.11 以上，不需安裝其他套件。

## 怎麼玩

**搭配 Claude Code（建議）**：在本專案開啟 Claude Code，說「開一局武俠」或「續玩〈存檔名〉」。

**只用 Python**（制式文字，自由輸入只做關鍵字比對）：

```
python3 -m engine genres
python3 -m engine new 我的存檔 wuxia --name 阿寒
python3 -m engine play 我的存檔
```

`play` 模式可輸入 1–3、任何想做的事、`狀態`、`使用 金創藥`、`指認 人名`、`離開`。其他指令見 `python3 -m engine -h`。

每局 4 章、共 20 回合。第 15 回合結束後可以提前指認；20 回合用完則必須指認或放棄。

## 存檔

| 檔案 | 內容 |
|---|---|
| `state.json` | 目前狀態，附校驗碼 |
| `secret.sealed` | 開局抽定的隱藏設定，之後不再寫入 |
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
- 條件（`when`）：`chapter_min`、`chapter_max`、`flags`、`no_flags`、`items`、`clues`、`facts`、`min_stats`、`min_clues`、`guess`。

載入時會檢查引用是否存在、是否保證有 3 個選項、謎題是否有解。改完執行 `python3 -m unittest`。
