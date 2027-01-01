"""載入題材包並檢查格式，讓題材作者在開局前就看到錯誤。"""
import tomllib
from pathlib import Path

from . import GameError, dice

ROOT = Path(__file__).resolve().parent.parent / "genres"
FILES = ("genre", "stats", "checks", "content", "secrets")
EFFECTS = {"text", "stat", "item", "trust", "flag", "clue", "fact"}
CONDITIONS = {"chapter_min", "chapter_max", "flags", "no_flags", "items", "clues", "facts",
              "min_stats", "min_clues", "guess"}
ACTION_KEYS = {"id", "name", "kind", "npc", "each_npc", "at", "stat", "difficulty", "weight", "once",
               "free", "ask", "min_trust", "cost", "keywords", "when", "success", "fail"}


def names() -> list[str]:
    return sorted(p.parent.name for p in ROOT.glob("*/genre.toml"))


def _fill(value, name: str):
    """把 {npc} 換成 NPC 名字。"""
    if isinstance(value, str):
        return value.replace("{npc}", name)
    if isinstance(value, dict):
        return {k: _fill(v, name) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, name) for v in value]
    return value


class Genre:
    def __init__(self, folder: Path):
        self.id = folder.name
        try:
            data = {f: tomllib.loads((folder / f"{f}.toml").read_text(encoding="utf-8")) for f in FILES}
        except FileNotFoundError as e:
            raise GameError(f"題材包「{self.id}」缺少檔案：{Path(e.filename).name}") from None
        except tomllib.TOMLDecodeError as e:
            raise GameError(f"題材包「{self.id}」TOML 格式錯誤：{e}") from None
        try:
            self.meta, self.checks, content = data["genre"], data["checks"], data["content"]
            self.labels, self.stats = self.meta["labels"], data["stats"]
            self.npcs, self.items = content["npcs"], content.get("items", {})
            self.locations, self.facts = content["locations"], content.get("facts", {})
            self.chapters, self.endings = content["chapters"], content["endings"]
            self.events = content.get("events", [])
            self.clues, self.candidates = data["secrets"]["clues"], data["secrets"]["candidates"]
            self.actions = {}
            for action in content["actions"]:
                for one in self._expand(action):
                    if one["id"] in self.actions:
                        raise GameError(f"題材包「{self.id}」行動代號重複：{one['id']}")
                    self.actions[one["id"]] = one
            self._validate()
        except (KeyError, TypeError) as e:
            raise GameError(f"題材包「{self.id}」欄位缺漏或型別錯誤：{e}") from None

    def _expand(self, action):
        if not action.get("each_npc"):
            return [action]
        return [_fill(action, n["name"]) | {"id": f"{action['id']}_{k}", "npc": k}
                for k, n in self.npcs.items()]

    @property
    def total_turns(self) -> int:
        return self.meta["turns_per_chapter"] * len(self.chapters)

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
                dice.roll(v, _Probe())

    def _when(self, where, w):
        self._refs(where, w, CONDITIONS, "條件欄位")
        self._refs(where, w.get("min_stats", {}), self.stats, "數值")
        self._refs(where, w.get("items", []), self.items, "物品")
        self._refs(where, w.get("clues", []), self.clues, "clue")
        self._refs(where, w.get("facts", []), self.facts, "fact")
        self._need(w.get("guess") in (None, "right", "wrong", "none"), f"{where} 的 guess 值錯誤")

    def _validate(self):
        for k in ("trust", "clue", "fact", "guess"):
            self._need(k in self.labels, f"labels 缺少 {k}")
        self._refs("genre", [self.meta["start_location"]], self.locations, "地點")
        self._refs("genre", self.meta.get("start_items", {}), self.items, "物品")
        self._refs("genre", [self.meta["default_free"]], self.actions, "行動")
        self._effects("upkeep", self.meta.get("upkeep", {}))
        for k, s in self.stats.items():
            self._need(s["min"] <= s["initial"] <= s["max"], f"數值 {k} 的初始值超出範圍")
            self._effects(f"數值 {k}", s.get("on_min", {}))
        for k, n in self.npcs.items():
            self._refs(f"NPC {k}", n.get("rivals", []), self.npcs, "NPC")
            self._need({"name", "desc", "trust", "refuse"} <= set(n), f"NPC {k} 欄位不完整")
        for k, i in self.items.items():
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
            self._when(where, a.get("when", {}))
            if "at" in a:
                self._refs(where, [a["at"]], self.locations, "地點")
            if "npc" in a:
                self._refs(where, [a["npc"]], self.npcs, "NPC")
            if "stat" in a:
                self._refs(where, [a["stat"]], self.stats, "數值")
                self._refs(where, [a["difficulty"]], self.checks["difficulty"], "難度")
            for result in ("success", "fail") if "stat" in a else ("success",):
                self._need("text" in a[result], f"{where} 的 {result} 缺少 text")
                self._effects(where, a[result], a.get("npc"))
        always = [a for a in self.actions.values() if not (
            a.get("free") or a.get("once") or a.get("when") or a.get("cost"))]
        self._need(len(always) >= 3, "至少要有 3 個隨時可做、可重複的行動，才能保證每回合 3 個選項")
        default = self.actions[self.meta["default_free"]]
        self._need(not (default.get("once") or default.get("when") or default.get("cost")),
                   "default_free 必須隨時可做")

        for c in self.chapters:
            self._need("title" in c and "intro" in c, "章節缺少 title 或 intro")
            self._effects(f"章節 {c['title']}", c.get("effects", {}))
        for e in self.events:
            self._when("事件", e.get("when", {}))
            self._need("text" in e, "事件缺少 text")
            self._effects("事件", e.get("effects", {}))
        for e in self.endings:
            self._when(f"結局 {e['title']}", e.get("when", {}))
        self._need(not self.endings[-1].get("when"), "最後一個結局不可設條件，作為保底")

        self._need(len(self.candidates) >= 2, "隱藏設定至少要有 2 個候選")
        for k, clue in self.clues.items():
            for c in self.candidates:
                self._need(c["traits"][clue["trait"]] in clue["text"], f"clue {k} 缺少 {c['id']} 對應的文字")
        prints = {tuple(c["traits"][x["trait"]] for x in self.clues.values()) for c in self.candidates}
        self._need(len(prints) == len(self.candidates), "有候選無法靠 clue 區分，謎題無解")


class _Probe:
    """檢查骰式用的假亂數。"""
    @staticmethod
    def randint(low, high):
        return low


def load(name: str) -> Genre:
    if name not in names():
        raise GameError(f"沒有題材「{name}」。可用題材：{'、'.join(names())}")
    return Genre(ROOT / name)
