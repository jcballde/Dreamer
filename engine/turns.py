"""回合流程：產生選項、解讀輸入、推進回合與章節、指認與結局。"""
import copy
import random

from . import GameError, expansion, genre as genres, items, relations, rules, secrets, state as st
from .storage import Save

OPTION_COUNT = 3


def _rng(save) -> random.Random:
    """每個步驟的亂數在開局就已決定，重新載入不能重骰。"""
    save.state["seq"] += 1
    return random.Random(f"{save.sealed['seed']}:{save.state['seq']}")


def _require(save, *phases):
    if save.state["phase"] not in phases:
        raise GameError({"over": "這一局已經結束。",
                         "guess": "回合已用完，請做出最後決定（guess）。"}[save.state["phase"]])


def _pick_options(save, genre, rng):
    state = save.state
    pool = [a for a in rules.available(state, genre) if not a.get("free")]
    picked = []
    while len(picked) < OPTION_COUNT:
        rest = [a for a in pool if a not in picked]
        kinds = {a["kind"] for a in picked}
        # 優先給類型不同、且不是剛做過的行動；湊不滿才放寬
        best = ([a for a in rest if a["kind"] not in kinds and a["id"] != state["last"]]
                or [a for a in rest if a["id"] != state["last"]] or rest)
        picked.append(rng.choices(best, [a.get("weight", 1) for a in best])[0])
    state["options"] = [a["id"] for a in picked]


def _enter_chapter(save, genre, rng) -> dict:
    number = st.chapter(save.state, genre)
    chapter = genre.chapter(number)
    changes = st.apply(save.state, genre, chapter.get("effects", {}), rng, save.sealed)
    save.log.append({"type": "chapter", "chapter": number, "changes": changes, "gained": []})
    return {"number": number, "title": chapter["title"], "text": chapter["intro"], "changes": changes}


def create_hero(save, genre, picks: dict, about: str, rng) -> list[str]:
    """套用創角的選擇，傳回變動；沒選的步驟用第一個選項。"""
    extra = set(picks) - {c["id"] for c in genre.creation}
    if extra:
        raise GameError(f"沒有這個創角步驟：{'、'.join(map(str, extra))}")
    changes = []
    save.state["profile"], save.state["about"] = {}, about
    for c in genre.creation:
        wanted = picks.get(c["id"], c["options"][0]["id"])
        option = next((o for o in c["options"] if o["id"] == wanted), None)
        if option is None:
            raise GameError(f"{c['title']}沒有「{wanted}」這個選項。")
        save.state["profile"][c["id"]] = option["id"]
        changes += st.apply(save.state, genre, option.get("effects", {}), rng, save.sealed)
    # 各人對主角身分的看法只反映在信任上，不列進變動，讓玩家自己從相處中察覺
    for k, n in genre.npcs.items():
        shift = relations.first_impression(n, genre, save.state["profile"]) - n["trust"]
        relations.change(save.state["relations"], genre.npcs, k, shift, 0)
    return changes


def start(save, genre, picks: dict | None = None, about: str = "") -> dict:
    rng = _rng(save)
    changes = create_hero(save, genre, picks or {}, about, rng)
    opening = _enter_chapter(save, genre, rng)
    opening["changes"][:0] = changes  # 與紀錄共用同一份清單
    _pick_options(save, genre, rng)
    return opening


class _Blank:
    """不落地的空白局，只供檢查創角選項。"""
    def __init__(self, genre):
        self.state, self.sealed = st.create(genre, ""), {}


def new_game(name: str, genre, player: str, seed: str | None = None,
             picks: dict | None = None, about: str = ""):
    """建立存檔並進入第一章，傳回 (存檔, 章節開場)。"""
    create_hero(_Blank(genre), genre, picks or {}, about, random.Random(0))  # 選項有錯就先報錯，不留下半個存檔
    save = Save.create(name, st.create(genre, player), secrets.draw(genre, seed), genre)
    opening = start(save, genre, picks, about)
    save.write()
    return save, opening


def match(text: str, state: dict, genre) -> dict:
    """自由輸入的關鍵字比對；比不到就用題材包的預設即興行動。"""
    named = [k for k, n in genre.npcs.items() if n["name"] in text]
    best, score = genre.actions[genre.meta["default_free"]], 0
    for a in rules.available(state, genre):
        if named and a.get("npc") and a["npc"] not in named:
            continue
        points = sum(len(w) for w in a.get("keywords", []) if w in text)
        if points and a.get("npc") in named:
            points += 2
        if points > score:
            best, score = a, points
    return best


def choose(save, genre, choice: str | None, text: str, action_id: str | None) -> dict:
    """把選項編號、自由輸入或指定行動轉成行動；不合法就報錯，不消耗回合。"""
    _require(save, "play")
    if action_id:
        action = next((a for a in rules.available(save.state, genre) if a["id"] == action_id), None)
        if not action:
            raise GameError(f"目前不能做「{action_id}」。用 actions 指令查看可用行動。")
        return action
    if choice:
        if choice not in [str(i + 1) for i in range(OPTION_COUNT)]:
            raise GameError(f"選項只有 1 到 {OPTION_COUNT}；其他想法請用 --text。")
        return genre.actions[save.state["options"][int(choice) - 1]]
    if not text.strip():
        raise GameError("請選一個選項，或輸入你想做的事。")
    return match(text, save.state, genre)


def act(save, genre, action: dict, text: str = "") -> dict:
    _require(save, "play")
    state, rng = save.state, _rng(save)
    known = set(state["clues"]) | set(state["facts"])
    number = st.chapter(state, genre)
    state["location"] = action.get("at", state["location"])
    goal = rules.goal(state, genre)
    result = rules.resolve(action, state, genre, rng, save.sealed)
    result["action"], event = action["name"], None

    events = [e for e in genre.events if rules.met(e.get("when", {}), state, genre)]
    if events and rng.randint(1, 100) <= genre.meta.get("event_chance", 0):
        found = rng.choice(events)
        event = {"text": found["text"],
                 "changes": st.apply(state, genre, found.get("effects", {}), rng, save.sealed)}
    result["event"] = event
    result["upkeep"] = st.apply(state, genre, genre.meta.get("upkeep", {}), rng, save.sealed)

    if (now := rules.goal(state, genre)) != goal and now:
        result["changes"].append(f"{genre.labels['goal']}：{now}")

    state["turn"] += 1
    state["last"] = action["id"]
    gained = [v for group in ("clues", "facts") for k, v in state[group].items() if k not in known]
    save.log.append({
        "type": "turn", "turn": state["turn"], "chapter": number, "action": action["name"],
        "input": text.strip(), "result": result["result"], "label": result["label"],
        "detail": result["detail"],
        "text": result["text"], "changes": result["changes"] + result["upkeep"],
        "event": event and event["text"], "event_changes": event["changes"] if event else [], "gained": gained,
        "stats": dict(state["stats"]), "relations": dict(state["relations"]),
    })
    result["chapter_end"] = number if state["turn"] % genre.meta["turns_per_chapter"] == 0 else None
    result["chapter"] = None
    if not genre.endless and state["turn"] >= genre.total_turns:
        state["phase"], state["options"] = "guess", []
    else:
        if result["chapter_end"]:
            result["chapter"] = _enter_chapter(save, genre, rng)
        _pick_options(save, genre, rng)
    return result


def use(save, genre, name: str) -> dict:
    """使用物品，不消耗回合。"""
    _require(save, "play")
    item = next((k for k, i in genre.items.items() if name in (k, i["name"])), None)
    if item is None:
        raise GameError("你身上沒有這樣物品。")
    effect = items.usable(save.state["items"], genre.items, item)
    rng = _rng(save)
    changes = st.apply(save.state, genre, {"item": {item: -1}}, rng, save.sealed)
    changes += st.apply(save.state, genre, effect, rng, save.sealed)
    _pick_options(save, genre, rng)
    save.log.append({"type": "use", "chapter": st.chapter(save.state, genre),
                     "item": genre.items[item]["name"], "changes": changes, "gained": []})
    return {"text": effect["text"], "changes": changes}


def next_chapter(state: dict, genre) -> int | None:
    """現在可以加寫第幾章；不能加寫時傳回 None。

    只有章節剛結束、新章還沒行動時可以，而且每章一次：改寫眼前這章，或在最後一章之後續寫。
    """
    per = genre.meta["turns_per_chapter"]
    if not genre.open or not state["turn"] or state["turn"] % per or state["phase"] == "over":
        return None
    number = state["turn"] // per + 1
    if number > genre.meta["expand"].get("max_chapters", number) or number in [a["chapter"] for a in genre.added]:
        return None
    return number


def _rehearse(state: dict, genre, sealed: dict, draft: dict):
    """在複本上把新內容全部套用一次，避免收下後才在遊玩途中出錯。"""
    try:
        for e in [x for a in draft["actions"] for x in (a["success"], a.get("fail", {}))] + [
                e.get("effects", {}) for e in draft.get("events", [])]:
            st.apply(copy.deepcopy(state), genre, e, random.Random(0), sealed, next(iter(genre.npcs)))
        for a in genre.actions.values():
            rules.met(a.get("when", {}), state, genre)
            rules.tag(a, state, genre)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise GameError(f"加寫章節：內容無法執行（{e}）") from None


def expand(save, genre, text: str | dict):
    """加入一章，傳回 (新的題材物件, 章節開場)。不合格就報錯，存檔不變。"""
    if not genre.open:
        raise GameError("這個題材是完整劇本，開局後不能加寫。")
    _require(save, "play", "guess")
    state, number = save.state, next_chapter(save.state, genre)
    if number is None:
        raise GameError("現在不能加寫：只能在一章剛結束、下一章還沒行動時加寫，每章一次，且不超過章數上限。")
    draft = expansion.parse(text) if isinstance(text, str) else text
    grown = genres.Genre(genre.id, genre.texts, genre.added + [{"chapter": number, "draft": draft}])
    expansion.check_growth(draft, grown.stats)
    expansion.check_story(draft, genre)
    for k, n in grown.npcs.items():
        state["relations"].setdefault(k, relations.first_impression(n, grown, state.get("profile", {})))
    _rehearse(state, grown, save.sealed, draft)
    rng = _rng(save)
    if state["phase"] == "guess":
        state["phase"] = "play"
        opening = _enter_chapter(save, grown, rng)
    else:
        chapter = grown.chapter(number)
        opening = {"number": number, "title": chapter["title"], "text": chapter["intro"], "changes": []}
    _pick_options(save, grown, rng)
    save.genre = grown
    return grown, opening


def upgradable(save) -> bool:
    """進行中的局能不能換成較新版的題材包。有隱藏答案的局一律不能換。"""
    g = save.genre
    if g.has_secret or save.state["phase"] == "over" or g.id not in genres.names():
        return False
    new = genres.load(g.id)
    return not new.has_secret and new.version > g.version


def upgrade(save, picks: dict | None = None, about: str = ""):
    """保留進度，換成新版題材包；新版才有的創角與開局物品，在這時補上。"""
    if not upgradable(save):
        raise GameError("這一局不能更新。")
    genre = genres.Genre(save.genre.id, genres.load(save.genre.id).texts, save.genre.added)
    state = save.state
    if not (set(state["items"]) <= set(genre.items) and set(state["stats"]) <= set(genre.stats)
            and state["location"] in genre.locations):
        raise GameError("新版劇本缺少這一局用到的內容，不能更新。")
    for k, n in genre.npcs.items():
        state["relations"].setdefault(k, relations.first_impression(n, genre, state.get("profile", {})))
    for k, d in genre.stats.items():
        state["stats"].setdefault(k, d["initial"])
    rng = _rng(save)
    late = {k: n for k, n in genre.meta.get("start_items", {}).items() if k not in save.genre.items}
    changes = st.apply(state, genre, {"item": late}, rng, save.sealed)
    if not state.get("profile"):
        changes += create_hero(save, genre, picks or {}, about, rng)
    save.log.append({"type": "upgrade", "chapter": st.chapter(state, genre), "changes": changes, "gained": []})
    if state["phase"] == "guess" and genre.endless:
        state["phase"] = "play"
        _enter_chapter(save, genre, rng)
    if state["phase"] == "play":
        _pick_options(save, genre, rng)
    save.replace_script(genre)


def can_guess(state: dict, genre) -> bool:
    return state["phase"] == "guess" or (
        state["phase"] == "play" and state["turn"] >= genre.meta["guess_from_turn"])


def guess(save, genre, name: str) -> dict:
    """最終指認，只有一次；name 為 none 代表放棄，沒有謎底的題材則是收尾。結束後才公布真相。"""
    _require(save, "play", "guess")
    state = save.state
    if not can_guess(state, genre):
        raise GameError(f"還太早。完成第 {genre.meta['guess_from_turn']} 回合後才能{genre.labels['guess']}。")
    if name == "none":
        state["guess"] = "none"
    else:
        target = next((c["id"] for c in genre.candidates if name in (c["id"], c["name"])), None)
        if target is None:
            raise GameError("沒有這個人選。可選：" + ("、".join(c["name"] for c in genre.candidates) or "none"))
        state["guess"] = "right" if secrets.verify(save.sealed, target) else "wrong"
    ending = next(e for e in genre.endings if rules.met(e.get("when", {}), state, genre))
    state["phase"], state["options"] = "over", []
    state["ending"] = f"{ending['title']}：{ending['text']}"
    for e in genre.epilogues:
        if rules.met(e.get("when", {}), state, genre):
            state["ending"] += f"\n\n{e['text']}"
    if genre.has_secret:
        state["ending"] += f"\n\n真相：{save.sealed['truth']}"
    save.log.append({"type": "end", "chapter": st.chapter(state, genre), "guess": state["guess"],
                     "ending": ending["title"], "gained": []})
    return {"text": state["ending"]}
