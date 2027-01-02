"""題材包體檢：大量模擬，找出拿不到的線索與過易、過難的問題。"""
import random
from collections import Counter

from . import rules, secrets, state as st, turns


class _Run:
    """不落地的存檔，只供模擬。"""
    def __init__(self, genre, seed):
        self.state, self.sealed, self.log = st.create(genre, ""), secrets.draw(genre, seed), []


def _deducible(run, genre) -> bool:
    """只憑玩家已知的資訊，是否只剩一位候選。"""
    answer = next(c for c in genre.candidates if c["id"] == run.sealed["answer"])
    traits = {genre.clues[c]["trait"] for c in run.state["clues"]}

    def excluded(c):
        for t in traits:
            source = genre.evidence[c["id"]][t]
            if (source == "desc" or source in run.state["facts"]) and c["traits"][t] != answer["traits"][t]:
                return True
        return False
    return sum(not excluded(c) for c in genre.candidates) == 1


def simulate(genre, games: int = 300, endless_turns: int = 60) -> dict:
    """一半的局亂選，一半的局優先選還能得到新資訊的選項。"""
    clues, used, results, solved = Counter(), set(), Counter(), {"random": 0, "focused": 0}
    for n in range(games):
        style = "focused" if n % 2 else "random"
        run, rng = _Run(genre, f"audit{n}"), random.Random(n)
        turns.start(run, genre, {c["id"]: rng.choice(c["options"])["id"] for c in genre.creation})
        while run.state["phase"] == "play" and run.state["turn"] < (genre.total_turns or endless_turns):
            options = [genre.actions[i] for i in run.state["options"]]
            if style == "focused":
                informative = [a for a in options if a["success"].get("clue") or a["success"].get("fact")]
                options = informative or options
            action = rng.choice(options)
            used.update(a["id"] for a in rules.available(run.state, genre))
            results[turns.act(run, genre, action)["result"]] += 1
        clues.update(list(run.state["clues"]))
        if genre.evidence:
            solved[style] += _deducible(run, genre)
    half = {"random": games - games // 2, "focused": games // 2}
    total = sum(results.values())
    return {
        "results": {k: results[k] / total for k in ("success", "fail", "refuse")},
        "clues": {k: clues[k] / games for k in genre.clues},
        "unused": [k for k in genre.actions if k not in used],
        "solved": {k: solved[k] / half[k] for k in solved} if genre.evidence else None,
    }


def problems(report: dict) -> list[str]:
    out = [f"線索 {k} 幾乎拿不到（{v:.0%}）" for k, v in report["clues"].items() if v < 0.1]
    out += [f"行動 {k} 從未出現" for k in report["unused"]]
    if report["solved"]:
        if report["solved"]["focused"] < 0.5:
            out.append("認真查案仍有一半以上的局解不開，太難")
        if report["solved"]["random"] > 0.7:
            out.append("亂選也常常解得開，太簡單")
    out += [f"整局幾乎不會{name}" for k, name in (("fail", "失敗"), ("refuse", "遭到拒絕"))
            if report["results"][k] < 0.03]
    return out
