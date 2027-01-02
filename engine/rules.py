"""解讀題材包的條件、行動可用性與判定。"""
from . import dice, items, relations, state as st


def met(when: dict, state: dict, genre) -> bool:
    ch = st.chapter(state, genre)
    return (
        when.get("chapter_min", 1) <= ch <= when.get("chapter_max", ch)
        and all(f in state["flags"] for f in when.get("flags", []))
        and not any(f in state["flags"] for f in when.get("no_flags", []))
        and all(i in state["items"] for i in when.get("items", []))
        and not any(i in state["items"] for i in when.get("no_items", []))
        and all(c in state["clues"] for c in when.get("clues", []))
        and all(f in state["facts"] for f in when.get("facts", []))
        and all(state["stats"][k] >= v for k, v in when.get("min_stats", {}).items())
        and all(state["stats"][k] <= v for k, v in when.get("max_stats", {}).items())
        and state["location"] in when.get("here", [state["location"]])
        and state["location"] not in when.get("not_here", [])
        and len(state["clues"]) >= when.get("min_clues", 0)
        and when.get("guess", state["guess"]) == state["guess"]
    )


def goal(state: dict, genre) -> str:
    """目前的長期目標：由上而下，最後一個符合條件的；沒有就是空字串。"""
    return next((g["text"] for g in reversed(genre.goals) if met(g.get("when", {}), state, genre)), "")


def available(state: dict, genre) -> list[dict]:
    """目前能做的所有行動，包含只供自由輸入使用的（free = true）。"""
    return [
        a for a in genre.actions.values()
        if a["id"] not in state["done"]
        and met(a.get("when", {}), state, genre)
        and all(state["stats"][k] - v >= genre.stats[k]["min"] for k, v in a.get("cost", {}).items())
    ]


def tag(action: dict, state: dict, genre) -> str:
    """選項後面的判定說明。"""
    bits = []
    if "stat" in action:
        bonus = items.bonus(state["items"], genre.items, action["stat"])
        value = state["stats"][action["stat"]]
        bits.append(f"{genre.stats[action['stat']]['name']} {value}{f'{bonus:+d}' if bonus else ''}"
                    f"，難度：{action['difficulty']}")
    bits += [f"消耗{genre.stats[k]['name']} {v}" for k, v in action.get("cost", {}).items()]
    return f"（{'；'.join(bits)}）" if bits else ""


def resolve(action: dict, state: dict, genre, rng, sealed: dict) -> dict:
    """執行一個行動：NPC 拒絕 → 付代價 → 擲骰 → 套用結果。"""
    npc = action.get("npc")
    if npc and relations.refuses(genre.checks["refusal"], state["relations"][npc], action, rng):
        refusal = genre.checks["refusal"]
        # 只是搭話而吃了閉門羹，不會讓關係更糟；有所求才會
        changes = st.apply(state, genre, refusal.get("effects", {}) if "ask" in action else {}, rng, sealed, npc)
        return {"result": "refuse", "label": "遭到拒絕", "detail": "", "changes": changes,
                "text": genre.npcs[npc]["refuse"]}

    changes = st.apply(state, genre, {"stat": {k: -v for k, v in action.get("cost", {}).items()}},
                       rng, sealed)
    label, detail, extra, result = "無須判定", "", {}, "success"
    if "stat" in action:
        value = state["stats"][action["stat"]] + items.bonus(state["items"], genre.items, action["stat"])
        outcome = dice.check(genre.checks, value, action["difficulty"], rng)
        extra, detail = outcome["tier"], outcome["detail"]
        label, result = extra["label"], extra["outcome"]
    effects = action[result]
    changes += st.apply(state, genre, effects, rng, sealed, npc)
    changes += st.apply(state, genre, extra.get("effects", {}), rng, sealed, npc)
    text = effects["text"] if isinstance(effects["text"], str) else rng.choice(effects["text"])
    if action.get("once") and result == "success":
        state["done"].append(action["id"])
    return {"result": result, "label": label, "detail": detail, "changes": changes,
            "text": text + extra.get("text", "")}
