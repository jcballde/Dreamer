"""物品：取得、消耗、加值。只計算，不直接改存檔。"""
from . import GameError


def change(bag: dict, item: str, amount: int) -> int:
    """傳回實際變動量；持有數不會低於 0。"""
    before = bag.get(item, 0)
    after = max(0, before + amount)
    if after:
        bag[item] = after
    else:
        bag.pop(item, None)
    return after - before


def bonus(bag: dict, defs: dict, stat: str) -> int:
    """持有中的物品對某項數值的加值。同種物品不疊加；同一個 slot（例如兵器）只算最好的那件。"""
    total, slots = 0, {}
    for i in bag:
        value = defs[i].get("bonus", {}).get(stat, 0)
        if slot := defs[i].get("slot"):
            slots.setdefault(slot, []).append(value)
        else:
            total += value
    return total + sum(max(v) for v in slots.values())


def usable(bag: dict, defs: dict, item: str) -> dict:
    if not bag.get(item):
        raise GameError("你身上沒有這樣物品。")
    use = defs[item].get("use")
    if not use:
        raise GameError(f"「{defs[item]['name']}」無法直接使用。")
    return use
