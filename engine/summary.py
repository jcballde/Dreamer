"""依事件紀錄產生章節摘要。只寫已公開的內容。"""

_RESULT = {"success": "成功", "fail": "失敗", "refuse": "遭拒"}


def _chapter(genre, number: int, entries: list[dict]) -> list[str]:
    turns = [e for e in entries if e["type"] == "turn"]
    lines = [f"## 第 {number} 章　{genre.chapters[number - 1]['title']}", "", "**經過**", ""]
    for e in turns:
        said = f"（玩家：{e['input']}）" if e["input"] else ""
        lines.append(f"- 第 {e['turn']} 回合：{e['action']}，{_RESULT[e['result']]}{said}")
    gained = [x for e in entries for x in e["gained"]]
    if gained:
        lines += ["", "**得知**", ""] + [f"- {x}" for x in gained]
    events = [e["event"] for e in turns if e.get("event")]
    if events:
        lines += ["", "**突發**", ""] + [f"- {x}" for x in events]
    last = turns[-1]
    stats = "、".join(f"{genre.stats[k]['name']} {v}" for k, v in last["stats"].items())
    trust = "、".join(f"{genre.npcs[k]['name']} {v}" for k, v in last["relations"].items())
    lines += ["", f"**章末狀態**：{stats}", "", f"**{genre.labels['trust']}**：{trust}", ""]
    return lines


def render(genre, state: dict, log: list[dict]) -> str:
    """已結束的每一章各一段；整份重建，因此重複執行結果相同。"""
    lines = [f"# {genre.meta['name']}　{state['player']}", ""]
    finished = state["turn"] // genre.meta["turns_per_chapter"]
    if state["ending"]:  # 提前指認時，未滿的章節也要收尾
        finished = max([finished] + [e["chapter"] for e in log if e["type"] == "turn"])
    for number in range(1, finished + 1):
        lines += _chapter(genre, number, [e for e in log if e["chapter"] == number])
    if state["ending"]:
        lines += ["## 結局", "", state["ending"], ""]
    return "\n".join(lines)
