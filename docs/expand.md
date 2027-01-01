# 逐章加寫（只限開放世界）

時機：一章剛結束、下一章還沒行動。每章一次。玩家想直接照原章節走，就跳過。

1. 先看 `python3 -m engine summary <存檔名>` 與 `status`，從玩家做過的選擇、惹過的人、沒收的尾延伸。
2. 把草稿寫到 `drafts/<存檔名>-<章數>.toml`，格式如下。
3. 執行 `python3 -m engine expand <存檔名> <草稿路徑>`。報錯就修草稿，不通過時存檔不會變。

```toml
[chapter]
title = "冰下暗道"
intro = "渡口的冰裂開了，底下露出一段石階。"

[locations]
tunnel = "冰下暗道"

[npcs.monk]
name = "枯木僧"
desc = "在暗道裡避雪的老僧。"
trust = 30
refuse = "老僧閉目不語。"

[[actions]]
id = "tunnel_search"
name = "舉火探查暗道"
kind = "search"
at = "tunnel"
stat = "wit"
difficulty = "中"
weight = 3
once = true
success = { text = "石壁上刻著舊日劍痕。", stat = { fame = 1 } }
fail = { text = "火把被風吹熄。", stat = { hp = -1 } }
```

也可以加 `[items.<代號>]`、`[facts]`、`[[events]]`。數值、難度與現有代號要用該題材既有的。建議每章 3–6 個行動。

## 界線
- 引擎會擋：改動數值定義、判定規則、隱藏設定、結局；覆寫既有內容；好處超過上限；有好處卻不擲骰。
- 引擎擋不了，要自己守住：不可寫出謎底，不可新增任何暗示候選人特徵的文字，不可與已發生的事矛盾。
- 加寫的內容用劇情交代，不要告訴玩家「我替你加了某某獎勵」。
