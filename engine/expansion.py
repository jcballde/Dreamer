"""中途加寫章節：只開放給 story = open 的題材包。

加寫的內容來自引擎外部，所以限制比題材包嚴格：只能新增，不能覆寫；
不能碰隱藏設定、數值定義、判定規則與結局；給的好處有上限，且必須經過擲骰。
"""
import tomllib

from . import GameError, dice

LIMITS = {"max_chapters", "stat", "trust", "item", "bonus"}
TABLES, LISTS = ("locations", "npcs", "items", "facts"), ("actions", "events")
GROUPS = ("stat", "trust", "item")
WORDS = {"id", "name", "kind", "at", "npc", "difficulty", "text", "title", "intro", "desc", "refuse", "home"}
NUMBERS = {"ask", "min_trust", "weight", "chapter_min", "chapter_max", "min_clues"}
MAX_SIZE = 12000


def _need(ok, message):
    if not ok:
        raise GameError(f"加寫章節：{message}")


def parse(text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise GameError(f"加寫章節 TOML 格式錯誤：{e}") from None


def _gains(effects: dict, limits: dict, where: str) -> bool:
    """檢查好處的上限，傳回這組效果有沒有好處。"""
    good = bool(effects.get("clue"))
    for group in GROUPS:
        for value in effects.get(group, {}).values():
            top = dice.highest(value)
            _need(top <= limits[group], f"{where} 的 {group} 最多 +{limits[group]}，現在是 +{top}")
            good = good or top > 0
    return good


def _words(value, where="草稿"):
    """該是文字或整數的欄位，型別都要對。"""
    if isinstance(value, dict):
        for k, v in value.items():
            _need(k not in WORDS or isinstance(v, str), f"{where} 的 {k} 必須是文字")
            _need(k not in NUMBERS or type(v) is int, f"{where} 的 {k} 必須是整數")
            _words(v, k)
    elif isinstance(value, list):
        for v in value:
            _words(v, where)


def inspect(draft: dict, limits: dict):
    """檢查單一章節草稿本身；引用是否存在由題材包檢查負責。"""
    _need(isinstance(draft, dict), "草稿格式錯誤")
    _need(len(str(draft)) <= MAX_SIZE, f"內容太長，最多 {MAX_SIZE} 字")
    _words(draft)
    for table in ("locations", "facts"):
        _need(all(isinstance(v, str) for v in draft.get(table, {}).values()), f"{table} 的內容必須是文字")
    allowed = {"chapter", *TABLES, *LISTS}
    _need(set(draft) <= allowed, f"不能包含 {sorted(set(draft) - allowed)}，只能有 {sorted(allowed)}")
    _need(set(draft.get("chapter", {})) == {"title", "intro"}, "chapter 必須剛好有 title 與 intro")
    _need(draft.get("actions"), "至少要有一個 actions")
    for a in draft["actions"]:
        where = f"行動 {a.get('id')}"
        good = [_gains(a.get(k, {}), limits, where) for k in ("success", "fail")]
        _need(not any(good) or "stat" in a, f"{where} 有好處就必須設 stat 與 difficulty，不能免擲骰")
        _need(not a.get("success", {}).get("clue") or a.get("once"), f"{where} 給 clue 必須設 once")
        _need(0 < a.get("weight", 1) <= 5, f"{where} 的 weight 須介於 1 到 5")
    for e in draft.get("events", []):
        _need(not e.get("effects", {}).get("clue"), "事件不能直接給 clue")
        _gains(e.get("effects", {}), limits, "事件")
    for k, i in draft.get("items", {}).items():
        _gains(i.get("use", {}), limits, f"物品 {k}")
        _need(all(v <= limits["bonus"] for v in i.get("bonus", {}).values()),
              f"物品 {k} 的 bonus 最多 +{limits['bonus']}")
    for k, n in draft.get("npcs", {}).items():
        _need(0 <= n.get("trust", -1) <= 50, f"NPC {k} 的初始 trust 須介於 0 到 50")
        _need("views" not in n, f"NPC {k} 不能有 views，請用 tags 標明類型")
        _need(isinstance(n.get("tags", []), list), f"NPC {k} 的 tags 必須是清單")


def check_growth(draft: dict, stats: dict):
    """標了 step 的數值成長要慢：單次不超過 step，而且必須是一次性的行動。"""
    def over(effects):
        return [k for k, v in effects.get("stat", {}).items()
                if "step" in stats[k] and dice.highest(v) > stats[k]["step"]]

    def grows(effects):
        return [k for k, v in effects.get("stat", {}).items() if "step" in stats[k] and dice.highest(v) > 0]
    for a in draft["actions"]:
        both = [a["success"], a.get("fail", {})]
        for e in both:
            _need(not over(e), f"行動 {a['id']} 的 {over(e)} 單次增加太多")
        _need(a.get("once") or not any(grows(e) for e in both), f"行動 {a['id']} 會提升能力，必須設 once")
    for e in [x.get("effects", {}) for x in draft.get("events", [])] + [
            i.get("use", {}) for i in draft.get("items", {}).values()]:
        _need(not grows(e), "事件與物品不能直接提升能力")


def check_story(draft: dict, genre):
    """主線只由題材包推進：加寫的內容不能動到目標用的旗標，也不能發出題材包原有的 fact。"""
    reserved = {f for g in genre.goals for key in ("flags", "no_flags") for f in g.get("when", {}).get(key, [])}
    own = set(draft.get("facts", {}))
    for e in [x for a in draft["actions"] for x in (a["success"], a.get("fail", {}))] + [
            x.get("effects", {}) for x in draft.get("events", [])]:
        _need(not reserved & set(e.get("flag", [])), "不能推進主線")
        _need(set(e.get("fact", [])) <= own, "fact 只能用這份草稿自己新增的")


def merge(content: dict, entry: dict, genre):
    """把 {"chapter": 章數, "draft": 草稿} 併入題材內容。"""
    _need(genre.open, "這個題材是完整劇本，開局後不能加寫。")
    number, draft = entry["chapter"], entry["draft"]
    try:
        inspect(draft, genre.meta["expand"])
    except (AttributeError, TypeError) as e:
        raise GameError(f"加寫章節：欄位型別錯誤（{e}）") from None
    if genre.endless:  # 沒有終點的題材，加寫的行動只保留三章，免得舊事越積越多
        for a in draft["actions"]:
            a.setdefault("when", {}).setdefault("chapter_max", number + 2)
    for table in TABLES:
        target = content.setdefault(table, {})
        clash = set(target) & set(draft.get(table, {}))
        _need(not clash, f"{table} 代號已存在，不能覆寫：{sorted(clash)}")
        target.update(draft.get(table, {}))
    for name in LISTS:
        content.setdefault(name, []).extend(draft.get(name, []))
    chapters = content["chapters"]
    if genre.endless and number > len(chapters):
        content.setdefault("rewrites", {})[number] = draft["chapter"]
    elif number > len(chapters):
        chapters.append(draft["chapter"])
    else:  # 只換標題與開場；原本的章首效果已經生效，予以保留
        chapters[number - 1] = chapters[number - 1] | draft["chapter"]
