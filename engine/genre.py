"""載入題材包並檢查格式，讓題材作者在開局前就看到錯誤。"""
import tomllib
from copy import deepcopy
from pathlib import Path

from . import GameError, dice, expansion, summary

ROOT = Path(__file__).resolve().parent.parent / "genres"
FILES = ("genre", "stats", "checks", "content", "secrets")
EFFECTS = {"text", "stat", "item", "trust", "flag", "clue", "fact"}
CONDITIONS = {"chapter_min", "chapter_max", "flags", "no_flags", "items", "no_items", "clues", "facts",
              "min_stats", "max_stats", "min_clues", "guess", "here", "not_here"}
ACTION_KEYS = {"id", "name", "kind", "npc", "each_npc", "each_location", "at", "stat", "difficulty", "weight", "once",
               "free", "ask", "min_trust", "cost", "keywords", "when", "success", "fail"}


def names() -> list[str]:
    return sorted(p.parent.name for p in ROOT.glob("*/genre.toml"))


def _fill(value, words: dict):
    """把 {npc} 之類的記號換成實際文字。"""
    if isinstance(value, str):
        for k, v in words.items():
            value = value.replace("{" + k + "}", v)
        return value
    if isinstance(value, dict):
        return {k: _fill(v, words) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, words) for v in value]
    return value


class Genre:
    """texts 是題材包各檔原文；added 是這一局中途加入的章節。兩者都會隨存檔保存。"""

    def __init__(self, name: str, texts: dict, added: list | tuple = ()):
        self.id, self.texts, self.added = name, texts, list(added)
        try:
            data = {f: tomllib.loads(texts[f]) for f in FILES}
        except tomllib.TOMLDecodeError as e:
            raise GameError(f"題材包「{self.id}」TOML 格式錯誤：{e}") from None
        try:
            self.meta, self.checks, content = data["genre"], data["checks"], data["content"]
            for entry in self.added:
                expansion.merge(content, deepcopy(entry), self)
            self.interludes, self.rewrites = content.get("interludes", []), content.get("rewrites", {})
            self.evidence = data["secrets"].get("evidence", {})
            self.labels, self.stats = self.meta["labels"], data["stats"]
            self.npcs = {k: {"home": self.meta["start_location"]} | n for k, n in content["npcs"].items()}
            self.items = content.get("items", {})
            self.locations, self.facts = content["locations"], content.get("facts", {})
            self.chapters, self.endings = content["chapters"], content["endings"]
            self.events = content.get("events", [])
            self.creation = content.get("creation", [])
            self.goals, self.epilogues = content.get("goals", []), content.get("epilogues", [])
            self.clues, self.candidates = data["secrets"].get("clues", {}), data["secrets"].get("candidates", [])
            self.actions, self._ids = {}, {a["id"] for a in content["actions"]}
            for action in content["actions"]:
                for one in self._expand(action):
                    if one["id"] in self.actions:
                        raise GameError(f"題材包「{self.id}」行動代號重複：{one['id']}")
                    self.actions[one["id"]] = one
            self._validate()
        except (KeyError, TypeError, AttributeError, ValueError) as e:
            raise GameError(f"題材包「{self.id}」欄位缺漏或型別錯誤：{e}") from None

    def _expand(self, action):
        """each_npc 替每位 NPC、each_location 替每個地點各產生一個；已有同代號的專屬行動就略過。"""
        if action.get("each_npc"):
            return [_fill(action, {"npc": n["name"], "home": n["home"]}) | {"id": f"{action['id']}_{k}", "npc": k}
                    for k, n in self.npcs.items() if f"{action['id']}_{k}" not in self._ids]
        if action.get("each_location"):
            return [_fill(action, {"place": n, "place_id": k}) | {"id": f"{action['id']}_{k}"}
                    for k, n in self.locations.items() if f"{action['id']}_{k}" not in self._ids]
        return [action]

    @property
    def open(self) -> bool:
        return self.meta["story"] == "open"

    @property
    def has_secret(self) -> bool:
        """有沒有要玩家找出的隱藏答案。"""
        return bool(self.candidates)

    @property
    def style_name(self) -> str:
        return "完整劇本" if not self.open else "可續寫的謎題" if self.has_secret else "開放世界"

    @property
    def endless(self) -> bool:
        """沒有回合上限，由玩家自己決定何時收尾。"""
        return bool(self.meta.get("endless"))

    @property
    def version(self) -> int:
        """題材包的版本；改版後，進行中的局可以選擇更新。"""
        return self.meta.get("version", 1)

    def chapter(self, number: int) -> dict:
        """第 number 章的標題、開場與效果；超過原有章數時，輪流使用過場。"""
        base = self.chapters[number - 1] if number <= len(self.chapters) else \
            self.interludes[(number - len(self.chapters) - 1) % len(self.interludes)]
        return base | self.rewrites.get(number, {})

    def summary(self, state: dict, log: list) -> str:
        return summary.render(self, state, log)

    @property
    def total_turns(self) -> int | None:
        return None if self.endless else self.meta["turns_per_chapter"] * len(self.chapters)

    # ---- 檢查 ----
    def _need(self, ok, message):
        if not ok:
            raise GameError(f"題材包「{self.id}」：{message}")

    def _refs(self, where, keys, pool, what):
        bad = [k for k in keys if k not in pool]
        self._need(not bad, f"{where} 引用了不存在的{what}：{bad}")

    def _effects(self, where, e, npc=None):
        self._refs(where, e, EFFECTS, "效果欄位")
        self._refs(where, e.get("stat", {}), self.stats, "數值")
        self._refs(where, e.get("item", {}), self.items, "物品")
        self._refs(where, e.get("clue", []), self.clues, "clue")
        self._refs(where, e.get("fact", []), self.facts, "fact")
        self._refs(where, e.get("trust", {}), set(self.npcs) | ({"*"} if npc else set()), "NPC")
        for group in ("stat", "item", "trust"):
            for v in e.get(group, {}).values():
                dice.highest(v)

    def _when(self, where, w):
        self._refs(where, w, CONDITIONS, "條件欄位")
        self._refs(where, w.get("min_stats", {}), self.stats, "數值")
        self._refs(where, w.get("max_stats", {}), self.stats, "數值")
        self._refs(where, w.get("here", []) + w.get("not_here", []), self.locations, "地點")
        self._refs(where, w.get("items", []) + w.get("no_items", []), self.items, "物品")
        self._refs(where, w.get("clues", []), self.clues, "clue")
        self._refs(where, w.get("facts", []), self.facts, "fact")
        self._need(w.get("guess") in (None, "right", "wrong", "none"), f"{where} 的 guess 值錯誤")

    def _validate(self):
        for k in ("trust", "clue", "fact", "guess"):
            self._need(k in self.labels, f"labels 缺少 {k}")
        self._refs("genre", [self.meta["start_location"]], self.locations, "地點")
        self._refs("genre", self.meta.get("start_items", {}), self.items, "物品")
        self._refs("genre", [self.meta["default_free"]], self.actions, "行動")
        self._need(self.meta["story"] in ("open", "scripted"), "story 只能是 open 或 scripted")
        if self.open:
            limits = expansion.LIMITS - ({"max_chapters"} if self.endless else set())
            self._need(set(self.meta["expand"]) == limits, f"expand 必須剛好有這些欄位：{sorted(limits)}")
        if self.endless:
            self._need(self.open and not self.has_secret and self.interludes,
                       "endless 只能用在沒有隱藏答案的 open 題材，而且要有 interludes")
        self._effects("upkeep", self.meta.get("upkeep", {}))
        for k, s in self.stats.items():
            self._need(s["min"] <= s["initial"] <= s["max"], f"數值 {k} 的初始值超出範圍")
            self._effects(f"數值 {k}", s.get("on_min", {}))
        for k, n in self.npcs.items():
            self._refs(f"NPC {k}", n.get("rivals", []), self.npcs, "NPC")
            self._refs(f"NPC {k}", [n["home"]], self.locations, "地點")
            self._need({"name", "desc", "trust", "refuse"} <= set(n), f"NPC {k} 欄位不完整")
            self._refs(f"NPC {k}", n.get("tags", []), self.meta.get("npc_tags", []), "人物類型")
            self._refs(f"NPC {k}", n.get("views", {}), {o["id"] for c in self.creation for o in c["options"]}, "創角選項")
            self._need(all(type(v) is int for v in n.get("views", {}).values()), f"NPC {k} 的 views 必須是整數")
        for k, i in self.items.items():
            self._need(not i.get("skill") or "skill" in self.labels, "有 skill 物品時，labels 要有 skill")
            self._refs(f"物品 {k}", i.get("bonus", {}), self.stats, "數值")
            self._effects(f"物品 {k}", i.get("use", {}))

        self._need(self.checks["mode"] in ("over", "under"), "mode 只能是 over 或 under")
        tiers = self.checks["tiers"]
        margins = [t["min_margin"] for t in tiers[:-1]]
        self._need(margins == sorted(margins, reverse=True) and "min_margin" not in tiers[-1],
                   "tiers 須由高到低排列，且最後一級不設 min_margin")
        for t in tiers:
            self._need(t["outcome"] in ("success", "fail"), "tier 的 outcome 只能是 success 或 fail")
            self._effects("tier", t.get("effects", {}))
        self._need({"base", "min", "max", "rival_ratio"} <= set(self.checks["refusal"]), "refusal 欄位不完整")
        self._effects("refusal", self.checks["refusal"].get("effects", {}), True)

        for a in self.actions.values():
            where = f"行動 {a['id']}"
            self._refs(where, a, ACTION_KEYS, "欄位")
            self._need("name" in a and "kind" in a, f"{where} 缺少 name 或 kind")
            self._refs(where, a.get("cost", {}), self.stats, "數值")
            self._need(all(type(v) is int and v > 0 for v in a.get("cost", {}).values()),
                       f"{where} 的 cost 必須是正整數")
            self._when(where, a.get("when", {}))
            if "at" in a:
                self._refs(where, [a["at"]], self.locations, "地點")
            if "npc" in a:
                self._refs(where, [a["npc"]], self.npcs, "NPC")
            if "stat" in a:
                self._refs(where, [a["stat"]], self.stats, "數值")
                self._refs(where, [a["difficulty"]], self.checks["difficulty"], "難度")
            for result in ("success", "fail") if "stat" in a else ("success",):
                text = a[result].get("text")
                self._need(text and all(isinstance(t, str) for t in ([text] if isinstance(text, str) else text)),
                           f"{where} 的 {result} 缺少 text")
                self._effects(where, a[result], a.get("npc"))
        always = [a for a in self.actions.values() if not (
            a.get("free") or a.get("once") or a.get("when") or a.get("cost"))]
        self._need(len(always) >= 3, "至少要有 3 個隨時可做、可重複的行動，才能保證每回合 3 個選項")
        default = self.actions[self.meta["default_free"]]
        self._need(not (default.get("once") or default.get("when") or default.get("cost")),
                   "default_free 必須隨時可做")

        for c in self.chapters + self.interludes:
            self._need("title" in c and "intro" in c, "章節缺少 title 或 intro")
            self._effects(f"章節 {c['title']}", c.get("effects", {}))
        for e in self.events:
            self._when("事件", e.get("when", {}))
            self._need("text" in e, "事件缺少 text")
            self._effects("事件", e.get("effects", {}))
        ids = [c["id"] for c in self.creation]
        self._need(len(ids) == len(set(ids)), "創角步驟的代號重複")
        for c in self.creation:
            options = c["options"]
            self._need(c["title"] and len(options) >= 2 and len({o["id"] for o in options}) == len(options),
                       f"創角步驟 {c['id']} 至少要有 2 個代號不同的選項")
            for o in options:
                self._need(isinstance(o["name"], str) and isinstance(o["desc"], str), f"創角選項 {o['id']} 欄位不完整")
                self._effects(f"創角選項 {o['id']}", o.get("effects", {}))
                self._refs(f"創角選項 {o['id']}", o.get("attitudes", {}), self.meta.get("npc_tags", []), "人物類型")
                self._need(all(type(v) is int for v in o.get("attitudes", {}).values()), f"創角選項 {o['id']} 的 attitudes 必須是整數")
                self._need(not o.get("attitudes") or o.get("regard"), f"創角選項 {o['id']} 有 attitudes 就要寫 regard")
        for e in self.endings:
            self._when(f"結局 {e['title']}", e.get("when", {}))
        for what, rows in (("目標", self.goals), ("尾聲", self.epilogues)):
            for e in rows:
                self._need(isinstance(e["text"], str), f"{what}缺少 text")
                self._when(what, e.get("when", {}))
        self._need(not self.goals or "goal" in self.labels, "有 goals 時，labels 要有 goal")
        self._need(not self.endings[-1].get("when"), "最後一個結局不可設條件，作為保底")

        if self.open and not self.candidates:
            self._need(not self.clues, "沒有隱藏設定候選，就不能有 clue")
            return
        self._need(len(self.candidates) >= 2, "隱藏設定至少要有 2 個候選")
        for k, clue in self.clues.items():
            for c in self.candidates:
                self._need(c["traits"][clue["trait"]] in clue["text"], f"clue {k} 缺少 {c['id']} 對應的文字")
        prints = {tuple(c["traits"][x["trait"]] for x in self.clues.values()) for c in self.candidates}
        self._need(len(prints) == len(self.candidates), "有候選無法靠 clue 區分，謎題無解")
        given = {c for a in self.actions.values() for c in a["success"].get("clue", [])}
        self._need(given >= set(self.clues), f"沒有任何行動能取得 clue：{sorted(set(self.clues) - given)}")
        if not self.open:
            self._need(self.evidence, "story = scripted 必須在 secrets.toml 填寫 evidence")
        if self.evidence:
            self._validate_evidence()
        if not self.open:
            self._validate_script()

    def _validate_evidence(self):
        """每位候選的每項特徵，都必須有玩家看得到的依據。"""
        given = {f for a in self.actions.values() for f in a["success"].get("fact", [])}
        for c in self.candidates:
            for trait in {x["trait"] for x in self.clues.values()}:
                source = self.evidence.get(c["id"], {}).get(trait)
                where = f"{c['name']} 的特徵 {trait}"
                self._need(source, f"{where} 沒有填 evidence，玩家無從比對")
                if source == "desc":
                    self._need(c["id"] in self.npcs, f"{where} 標為 desc，但沒有同代號的 NPC")
                else:
                    self._refs(where, [source], self.facts, "fact")
                    self._need(source in given, f"{where} 的依據 {source} 沒有任何行動能取得")

    def _validate_script(self):
        """完整劇本的額外要求：旗標都有來源，而且漏掉任何一條 clue 仍解得開。"""
        flags, wanted = set(), set()
        blocks = [e for a in self.actions.values() for e in (a["success"], a.get("fail", {}))]
        blocks += [e.get("effects", {}) for e in self.events + self.chapters]
        for b in blocks:
            flags |= set(b.get("flag", []))
        for x in [*self.actions.values(), *self.events, *self.endings]:
            wanted |= set(x.get("when", {}).get("flags", []))
        self._need(wanted <= flags, f"有條件用到、卻沒有來源的旗標：{sorted(wanted - flags)}")
        for lost in self.clues:
            left = [x["trait"] for k, x in self.clues.items() if k != lost]
            prints = {tuple(c["traits"][t] for t in left) for c in self.candidates}
            self._need(len(prints) == len(self.candidates), f"漏掉 clue {lost} 就無解，請增加備援線索")


def load(name: str) -> Genre:
    if name not in names():
        raise GameError(f"沒有題材「{name}」。可用題材：{'、'.join(names())}")
    texts = {}
    for f in FILES:
        try:
            texts[f] = (ROOT / name / f"{f}.toml").read_text(encoding="utf-8")
        except FileNotFoundError:
            raise GameError(f"題材包「{name}」缺少檔案：{f}.toml") from None
    return Genre(name, texts)
