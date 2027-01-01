"""擲骰與成敗等級。"""
import random
import re

from . import GameError

_DICE = re.compile(r"([+-]?)(\d+)d(\d+)([+-]\d+)?")


def roll(expr, rng: random.Random) -> int:
    """擲 '2d10'、'-1d4'、'1d6+2'；整數原樣傳回。"""
    if isinstance(expr, int):
        return expr
    m = _DICE.fullmatch(str(expr).replace(" ", ""))
    if not m or int(m[2]) < 1 or int(m[3]) < 1:
        raise GameError(f"骰式格式錯誤：{expr}")
    total = sum(rng.randint(1, int(m[3])) for _ in range(int(m[2])))
    return (-total if m[1] == "-" else total) + int(m[4] or 0)


def highest(expr) -> int:
    """骰式可能擲出的最大值。"""
    return max(roll(expr, _Fixed(0)), roll(expr, _Fixed(1)))


class _Fixed:
    """每顆骰都擲出最小值（0）或最大值（1）的假亂數。"""
    def __init__(self, end):
        self.end = end

    def randint(self, low, high):
        return (low, high)[self.end]


def check(rules: dict, value: int, difficulty: str, rng: random.Random) -> dict:
    """依題材包的判定規則擲骰。

    mode = "over"：骰值＋數值 >= 難度；mode = "under"：骰值 <= 數值＋難度修正。
    """
    rolled = roll(rules["dice"], rng)
    level = rules["difficulty"][difficulty]
    if rules["mode"] == "over":
        margin = rolled + value - level
        detail = f"{rules['dice']} 擲出 {rolled} ＋ {value}，難度 {level}"
    else:
        target = value + level
        margin = target - rolled
        detail = f"{rules['dice']} 擲出 {rolled}，須小於等於 {target}"
    tier = next(t for t in rules["tiers"] if margin >= t.get("min_margin", margin))
    return {"roll": rolled, "margin": margin, "detail": detail, "tier": tier}
