"""遊戲狀態。apply() 是數值、物品、關係、旗標變更的唯一入口。"""
from . import dice, items, relations


def create(genre, player: str) -> dict:
    return {
        "genre": genre.id, "player": player, "turn": 0, "seq": 0, "phase": "play",
        "location": genre.meta["start_location"],
        "stats": {k: s["initial"] for k, s in genre.stats.items()},
        "items": dict(genre.meta.get("start_items", {})),
        "relations": {k: n["trust"] for k, n in genre.npcs.items()},
        "flags": [], "clues": {}, "facts": {}, "done": [], "options": [], "last": None,
        "guess": None, "ending": None, "profile": {}, "about": "",
    }


def chapter(state: dict, genre) -> int:
    """目前章數（從 1 起算）。"""
    number = state["turn"] // genre.meta["turns_per_chapter"] + 1
    return number if genre.endless else min(number, len(genre.chapters))


def profile(state: dict, genre) -> list[dict]:
    """玩家開局時選的身分。舊存檔或沒有創角的題材是空的。"""
    chosen = state.get("profile", {})
    return [{"title": c["title"], "name": o["name"], "text": o.get("text", ""), "regard": o.get("regard", "")}
            for c in genre.creation for o in c["options"] if chosen.get(c["id"]) == o["id"]]


def _signed(n: int) -> str:
    return f"{n:+d}"


def _stat(state, genre, key, delta, out):
    spec = genre.stats[key]
    before = state["stats"][key]
    after = min(spec["max"], max(spec["min"], before + delta))
    if after == before:
        return False
    state["stats"][key] = after
    out.append(f"{spec['name']} {_signed(after - before)}（{after}/{spec['max']}）")
    return after == spec["min"]


def apply(state: dict, genre, effects: dict, rng, sealed: dict, npc: str | None = None) -> list[str]:
    """套用題材包定義的效果，傳回給人看的變動清單。"""
    out, bottomed = [], []
    for key, value in effects.get("stat", {}).items():
        if _stat(state, genre, key, dice.roll(value, rng), out):
            bottomed.append(key)
    for key, value in effects.get("item", {}).items():
        delta = items.change(state["items"], key, dice.roll(value, rng))
        if delta > 0 and genre.items[key].get("skill"):
            out.append(f"學會{genre.labels['skill']}：{genre.items[key]['name']}")
        elif delta:
            out.append(f"{genre.items[key]['name']} {_signed(delta)}")
    for key, value in effects.get("trust", {}).items():
        who = npc if key == "*" else key
        changed = relations.change(state["relations"], genre.npcs, who,
                                   dice.roll(value, rng), genre.checks["refusal"]["rival_ratio"])
        for n, d in changed.items():
            out.append(f"{genre.npcs[n]['name']}的{genre.labels['trust']} {_signed(d)}")
    for flag in effects.get("flag", []):
        if flag not in state["flags"]:
            state["flags"].append(flag)
    for clue in effects.get("clue", []):
        if clue not in state["clues"]:
            state["clues"][clue] = sealed["clues"][clue]
            out.append(f"{genre.labels['clue']}【{genre.clues[clue]['name']}】{sealed['clues'][clue]}")
    for fact in effects.get("fact", []):
        if fact not in state["facts"]:
            state["facts"][fact] = genre.facts[fact]
            out.append(f"{genre.labels['fact']}：{genre.facts[fact]}")
    # 數值見底的後果由題材包決定；只處理一層，避免連鎖
    for key in bottomed:
        rule = genre.stats[key].get("on_min")
        if rule:
            out.append(rule["text"])
            for k, v in rule.get("stat", {}).items():
                _stat(state, genre, k, dice.roll(v, rng), out)
    return out
