"""NPC 關係與拒絕判定。"""
import random

LOW, HIGH = 0, 100


def change(relations: dict, npcs: dict, npc: str, amount: int, rival_ratio: float) -> dict:
    """調整信任。信任上升時，與該 NPC 對立的人會依比例下降。傳回 {npc: 實際變動}。"""
    wanted = {npc: amount}
    if amount > 0:
        for rival in npcs[npc].get("rivals", []):
            wanted[rival] = -int(amount * rival_ratio)
    done = {}
    for who, delta in wanted.items():
        before = relations[who]
        relations[who] = min(HIGH, max(LOW, before + delta))
        if relations[who] != before:
            done[who] = relations[who] - before
    return done


def first_impression(npc: dict, genre, profile: dict) -> int:
    """初次見面的信任：本人的基準，加上他對主角身分的看法。

    看法通常依人物類型（tags）決定；人物自己的 views 有寫到的身分，就改用他個人的判斷。
    """
    total = npc["trust"]
    for c in genre.creation:
        for o in c["options"]:
            if profile.get(c["id"]) == o["id"]:
                by_type = sum(o.get("attitudes", {}).get(t, 0) for t in npc.get("tags", []))
                total += npc.get("views", {}).get(o["id"], by_type)
    return min(HIGH, max(LOW, total))


def refuses(rules: dict, trust: int, action: dict, rng: random.Random) -> bool:
    """NPC 是否拒絕。低於 min_trust 必定拒絕；否則要求越重、信任越低越容易被拒。"""
    if trust < action.get("min_trust", 0):
        return True
    if "ask" not in action:
        return False
    chance = rules["base"] + action["ask"] - trust
    chance = min(rules["max"], max(rules["min"], chance))
    return rng.randint(1, 100) <= chance
