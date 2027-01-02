import contextlib
import io
import json
import os
import random
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from engine import GameError, api, audit, browser, dice, genre as genres, gm, items, relations, rules, secrets, state as st, turns, web
from engine.__main__ import main
from engine.storage import Save


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"DREAMER_SAVES": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue() + err.getvalue()

    def new(self, genre="wuxia", seed="s", name="t"):
        g = genres.load(genre)
        save = Save.create(name, st.create(g, "測試"), secrets.draw(g, seed), g)
        turns.start(save, g)
        save.write()
        return save, g


class FullGame(Base):
    def test_every_genre_plays_through_from_cli(self):
        for name in genres.names():
            g = genres.load(name)
            with self.subTest(name):
                turns_ = g.total_turns or 45
                picks = [f"{c['id']}={c['options'][-1]['id']}" for c in g.creation]
                code, out = self.cli("new", name, name, *(["--pick", *picks] if picks else []))
                self.assertEqual(code, 0, out)
                truths = [c["truth"] for c in g.candidates]
                for turn in range(1, turns_ + 1):
                    self.assertIn("1. ", out)
                    self.assertIn("3. ", out)
                    args = [str(turn % 3 + 1)] if turn % 4 else ["--text", "我想試試別的辦法"]
                    code, out = self.cli("act", name, *args)
                    self.assertEqual(code, 0, out)
                    self.assertFalse(any(t in out for t in truths))
                    summary = (self.root / name / "summary.md").read_text()
                    self.assertEqual(summary.count("## 第"), turn // 5)
                if not g.endless:
                    self.assertEqual(self.cli("act", name, "1")[0], 1)
                code, out = self.cli("guess", name, g.candidates[0]["name"] if g.has_secret else "none")
                self.assertEqual(code, 0, out)
                self.assertEqual(any(t in out for t in truths), g.has_secret)
                self.assertEqual("真相" in out, g.has_secret)
                self.assertIn("## 結局", self.cli("summary", name)[1])
                self.assertEqual(self.cli("guess", name, "none")[0], 1)

    def test_many_random_games_hold_invariants(self):
        for name in genres.names():
            g = genres.load(name)
            seen = set()
            for n in range(150):
                pick = random.Random(n)
                save = Save(f"x{n}", st.create(g, "測試"), secrets.draw(g, str(n)), "", [])
                before = json.dumps(save.sealed)
                turns.start(save, g)
                for _ in range(g.total_turns or 45):
                    self.assertEqual(len(set(save.state["options"])), 3)
                    pool = rules.available(save.state, g)
                    action = pick.choice(pool) if n % 2 else g.actions[pick.choice(save.state["options"])]
                    seen.add(turns.act(save, g, action)["result"])
                    for k, v in save.state["stats"].items():
                        self.assertTrue(g.stats[k]["min"] <= v <= g.stats[k]["max"])
                self.assertEqual(save.state["phase"], "play" if g.endless else "guess")
                self.assertEqual(json.dumps(save.sealed), before)
            self.assertEqual(seen, {"success", "fail", "refuse"})


class Master(Base):
    """主持人模式：骰子、數值、帳本都由程式把關。"""
    STORY = "你推開門。"

    def setUp(self):
        super().setUp()
        self.world = gm.load("qingxi")
        self.save = gm.new("t", self.world, "阿青", {"origin": "=逐出師門的廚師", "strong": "speech"}, "怕水", seed="s")

    def tell(self, lenient=False, story=STORY, **data):
        gm.reply(self.save, self.save.state["seq"], f"{story}\n===\n{json.dumps(data, ensure_ascii=False)}", lenient)

    def say(self, text="我走進去", **more):
        gm.say(self.save, self.save.state["seq"], text=text, **more)

    def test_every_world_loads_and_hides_its_plot(self):
        for name in gm.names():
            w = gm.load(name)
            save = gm.new(name, w, "甲", {}, seed="s")
            hidden = [*w.plots, *w.secret_people.values()]
            self.assertTrue(save.sealed["plot"] in gm.prompt(save))
            shown = json.dumps([gm.view(save), gm.home()], ensure_ascii=False) + (self.root / name / "summary.md").read_text()
            self.assertFalse([h for h in hidden if h.strip()[:30] in shown])

    def test_hero_is_free_form_and_counts_as_trait(self):
        s = self.save.state
        self.assertEqual(s["stats"]["speech"], 4 + 2 - 1)
        self.assertIn("逐出師門的廚師", gm.assets(s))
        self.assertNotIn("闖出名號", gm.assets(s))
        for bad in ({"origin": "="}, {"strong": "=全部"}, {"x": "y"}):
            with self.assertRaises(GameError):
                gm.new("bad", self.world, "甲", bad)
        self.assertFalse((self.root / "bad").exists())

    def test_roll_is_made_by_engine_and_survives_reload(self):
        self.tell(scene={"place": "茶棚"}, options=[{"text": "問路"}, {"text": "硬闖", "stat": "arm", "difficulty": "難", "help": "神劍"}])
        self.assertEqual([o["tag"] for o in gm.view(self.save)["options"]], ["", "武藝 4；難"])
        self.say("我騙他我是官差")
        gm.reply(self.save, self.save.state["seq"], '{"check": {"stat": "speech", "difficulty": "中", "help": "逐出師門的廚師", "hinder": "沒有的傷"}}')
        roll = Save.load("t").state["pending"]["roll"]
        self.assertEqual((roll["help"], roll["hinder"]), ("逐出師門的廚師", None))
        self.assertIn(roll["label"], gm.prompt(self.save))
        seq = self.save.state["seq"]
        for again in (lambda: self.say("算了"), lambda: gm.reply(self.save, seq, '{"check": {"stat": "arm", "difficulty": "易"}}')):
            with self.assertRaises(GameError):
                again()
            self.save = Save.load("t")
        self.tell()
        self.assertIsNone(self.save.state["pending"])
        self.assertEqual(gm.view(self.save)["history"][-1]["label"], roll["label"])

    def test_bad_replies_change_nothing(self):
        before = json.dumps(self.save.state["stats"])
        for data in ({"stats": {"arm": 3}}, {"stats": {"silver": -6}}, {"items": [{"name": "金創藥", "count": -5}]},
                     {"skill": {"name": "絕世神功"}}, {"chapter_end": {"summary": "x"}}):
            with self.assertRaises(GameError):
                self.tell(**data)
            self.save = Save.load("t")
            self.assertEqual(json.dumps(self.save.state["stats"]), before)
        for text in ("只有故事", "===", "故事\n===\n[1]", '{"check": {"stat": "hp", "difficulty": "中"}}'):
            with self.assertRaises(GameError):
                gm.reply(self.save, self.save.state["seq"], text)
            self.save = Save.load("t")
        # 第二次仍不合規則：略過不合理的部分，故事繼續
        self.tell(lenient=True, stats={"arm": 3, "silver": -6, "hp": -99}, skill={"name": "神功"}, people="亂寫", threads=[1])
        self.assertEqual((self.save.state["stats"]["arm"], self.save.state["stats"]["silver"], self.save.state["stats"]["hp"]), (4, 5, 6))
        self.assertEqual(self.save.state["skills"], {})

    def test_chapter_ends_by_event_then_hero_grows(self):
        self.tell(threads=[{"name": "討糧", "note": "三天後", "done": False}])
        for _ in range(12):  # 回合再多，事情沒了結就不換章
            self.say(); self.tell()
        self.assertEqual(len(self.save.state["chapters"]), 1)
        self.say()
        self.tell(threads=[{"name": "討糧", "note": "談成了", "done": True}], chapter_end={"summary": "保住了糧。", "next_title": "過河"})
        self.assertEqual([c["title"] for c in self.save.state["chapters"]], ["三日之期", "過河"])
        self.assertIn("保住了糧", (self.root / "t/summary.md").read_text())
        gm.grow(self.save, self.save.state["seq"], "wit")
        self.assertEqual(self.save.state["stats"]["wit"], 5)
        with self.assertRaises(GameError):
            gm.grow(self.save, self.save.state["seq"], "wit")

    def test_people_memory_and_private_motives(self):
        self.tell(people=[{"name": "阿福", "desc": "挑夫", "want": "偷走舊劍", "trust": 99}], memory=["答應幫阿福"],
                  conditions=[{"name": "扭傷", "desc": "跑不快"}], stats={"hp": -4})
        v = json.dumps(gm.view(self.save), ensure_ascii=False)
        self.assertIn("阿福", v); self.assertIn("扭傷", v); self.assertNotIn("偷走舊劍", v)
        self.assertEqual(self.save.state["people"]["阿福"]["trust"], 40)
        self.say("我去找阿福")
        for word in ("偷走舊劍", "答應幫阿福", "跑不快", "怕水", "逐出師門的廚師"):
            self.assertIn(word, gm.prompt(self.save))
        for _ in range(2):
            self.tell(stats={"hp": -4}); self.say()
        self.assertIn("重傷倒下", self.save.state["conditions"])

    def test_out_of_character_and_ending(self):
        self.tell()
        turn = self.save.state["turn"]
        self.say("我明明沒帶火把", kind="ooc")
        self.assertNotIn('"check": {"stat"', gm.prompt(self.save))
        self.tell()
        self.assertEqual(self.save.state["turn"], turn)
        gm.say(self.save, self.save.state["seq"], kind="finish")
        self.tell(story="他走了。")
        self.assertEqual(Save.load("t").state["ending"], "他走了。")
        with self.assertRaises(GameError):
            self.say()

    def test_long_game_through_browser_stays_small(self):
        call = lambda c, o, **b: json.loads(browser.call(c, json.dumps({"save": "w", "files": o.get("files"), "parts": o.get("parts"), "chunks": o.get("chunks"), **b})))
        out = json.loads(browser.call("new", json.dumps({"genre": "qingxi", "save": "w", "name": "甲"})))
        story = "風" * 350
        for n in range(60):
            if n:
                out = call("say", out, seq=out["view"]["seq"], text="我" * 60)
            text = f"{story}\n===\n" + json.dumps({"memory": ["記" * 90] * 3, "people": [{"name": f"路人{n}", "desc": "述" * 50, "want": "想" * 50}]}, ensure_ascii=False)
            out = call("reply", out, seq=out["view"]["seq"], text=text)
            self.assertIn("view", out, out)
        self.assertEqual(out["view"]["turn"], 60)
        out = call("say", out, seq=out["view"]["seq"], text="走")
        self.assertLess(len(call("prompt", out)["prompt"]), 25000)
        self.assertLess(len(json.dumps(out["files"], ensure_ascii=False).encode()), 200_000)


class Integrity(Base):
    def assert_rejected(self):
        with self.assertRaises(GameError):
            Save.load("t")

    def test_edited_stat_is_rejected(self):
        self.new()
        path = self.root / "t/state.json"
        data = json.loads(path.read_text())
        data["body"]["state"]["stats"]["hp"] = 1
        path.write_text(json.dumps(data))
        self.assert_rejected()

    def test_replaced_secret_is_rejected(self):
        save, _ = self.new()
        path = self.root / "t/secret.sealed"
        path.chmod(0o644)
        path.write_bytes(secrets.seal(save.sealed | {"answer": "other"}))
        self.assert_rejected()
        path.write_bytes(b"???")
        self.assert_rejected()

    def test_edited_log_is_rejected(self):
        self.new()
        path = self.root / "t/log.jsonl"
        path.write_text(path.read_text().replace("chapter", "chapteR", 1))
        self.assert_rejected()

    def test_interrupted_write_recovers(self):
        save, _ = self.new()
        path = self.root / "t/log.jsonl"
        good = path.read_bytes()
        path.write_bytes(good + b'{"type": "tu')
        self.assertEqual(Save.load("t").state, save.state)
        self.assertEqual(path.read_bytes(), good)

    def test_secret_file_never_changes_and_is_not_plain(self):
        _, g = self.new()
        path = self.root / "t/secret.sealed"
        before = path.read_bytes()
        for _ in range(20):
            self.cli("act", "t", "1")
        self.assertEqual(path.read_bytes(), before)
        for c in g.candidates:
            self.assertNotIn(c["truth"].encode(), before)
        self.assertNotIn("answer", (self.root / "t/state.json").read_text())

    def test_reload_cannot_reroll(self):
        save, g = self.new()
        a = turns.act(Save.load("t"), g, g.actions["patrol"])
        b = turns.act(Save.load("t"), g, g.actions["patrol"])
        self.assertEqual(a, b)

    def test_bad_names_and_duplicates(self):
        for bad in ("../x", "a/b", "", "."):
            self.assertEqual(self.cli("new", bad, "wuxia")[0], 1)
        self.new()
        self.assertEqual(self.cli("new", "t", "wuxia")[0], 1)
        self.assertEqual(self.cli("new", "ok", "沒有")[0], 1)


class Mechanics(Base):
    def test_dice(self):
        rng = random.Random(1)
        self.assertEqual(dice.roll(-3, rng), -3)
        for _ in range(200):
            self.assertTrue(3 <= dice.roll("1d4+2", rng) <= 6)
            self.assertTrue(-8 <= dice.roll("-2d4", rng) <= -2)
        with self.assertRaises(GameError):
            dice.roll("abc", rng)

    def test_over_and_under_tiers(self):
        tiers = [{"min_margin": 0, "label": "成"}, {"label": "敗"}]
        over = {"mode": "over", "dice": "1d1", "difficulty": {"d": 5}, "tiers": tiers}
        under = {"mode": "under", "dice": "1d1", "difficulty": {"d": 0}, "tiers": tiers}
        rng = random.Random()
        self.assertEqual(dice.check(over, 4, "d", rng)["tier"]["label"], "成")
        self.assertEqual(dice.check(over, 3, "d", rng)["tier"]["label"], "敗")
        self.assertEqual(dice.check(under, 1, "d", rng)["tier"]["label"], "成")
        self.assertEqual(dice.check(under, 0, "d", rng)["tier"]["label"], "敗")

    def test_npc_refusal(self):
        rule = {"base": 40, "min": 5, "max": 90}
        rng = random.Random(1)
        self.assertTrue(relations.refuses(rule, 10, {"min_trust": 11}, rng))
        count = sum(relations.refuses(rule, 40, {"ask": 30}, rng) for _ in range(2000))
        self.assertTrue(500 < count < 700)

    def test_rival_trust_drops(self):
        save, g = self.new()
        st.apply(save.state, g, {"trust": {"lu": 10}}, random.Random(), save.sealed)
        self.assertEqual((save.state["relations"]["lu"], save.state["relations"]["tie"]), (55, 35))

    def test_bottomed_stat_triggers_consequence(self):
        save, g = self.new()
        st.apply(save.state, g, {"stat": {"hp": -99}}, random.Random(), save.sealed)
        self.assertEqual((save.state["stats"]["hp"], save.state["stats"]["fame"]), (6, -2))

    def test_item_use_costs_no_turn(self):
        self.new()
        code, out = self.cli("use", "t", "金創藥")
        self.assertEqual(code, 0, out)
        s = Save.load("t").state
        self.assertEqual((s["turn"], s["items"]["salve"]), (0, 1))
        self.assertEqual(self.cli("use", "t", "踏雪靴")[0], 1)

    def test_free_text_matching(self):
        save, g = self.new()
        for text, want in {"我要打坐調息": "rest", "向白蘇打聽輕功": "ask_bai",
                           "跟鐵萬山聊天": "chat_tie", "唱一首歌": "improv_wit"}.items():
            self.assertEqual(turns.match(text, save.state, g)["id"], want, text)

    def test_invalid_input_costs_no_turn(self):
        self.new()
        for args in (["9"], ["abc"], ["--as", "night"], []):
            self.assertEqual(self.cli("act", "t", *args)[0], 1)
        self.assertEqual(self.cli("guess", "t", "白蘇")[0], 1)
        self.assertEqual(Save.load("t").state["turn"], 0)


# 直接取用說明文件的範例，確保範例真的能用
DRAFT = (genres.ROOT.parent / "docs/expand.md").read_text().split("```toml\n")[1].split("```")[0]


class Expansion(Base):
    def advance(self, count):
        for _ in range(count):
            self.assertEqual(self.cli("act", "t", "1")[0], 0)

    def expand(self, text=DRAFT):
        path = self.root / "draft.toml"
        path.write_text(text)
        return self.cli("expand", "t", str(path))

    def test_rewrites_next_chapter_and_persists(self):
        self.new()
        self.assertEqual(self.expand()[0], 1)  # 開局不行
        self.advance(5)
        sealed = (self.root / "t/secret.sealed").read_bytes()
        code, out = self.expand()
        self.assertEqual(code, 0, out)
        self.assertIn("冰下暗道", out)
        self.assertEqual(self.expand()[0], 1)  # 每章一次
        ids = self.cli("actions", "t")[1]
        self.assertIn("tunnel_search", ids)
        self.assertIn("chat_monk", ids)
        self.assertEqual(Save.load("t").state["relations"]["monk"], 30)
        self.advance(5)
        self.assertIn("第 2 章　冰下暗道", self.cli("summary", "t")[1])
        self.assertEqual((self.root / "t/secret.sealed").read_bytes(), sealed)

    def test_extends_past_last_chapter_up_to_limit(self):
        self.new()
        self.advance(20)
        self.assertEqual(Save.load("t").state["phase"], "guess")
        for n in range(5, 9):
            text = DRAFT.replace("tunnel", f"tunnel{n}").replace("monk", f"monk{n}")
            code, out = self.expand(text)
            self.assertEqual(code, 0, out)
            self.advance(5)
        self.assertEqual(Save.load("t").state["turn"], 40)
        self.assertEqual(self.expand(DRAFT)[0], 1)
        self.assertEqual(self.cli("guess", "t", "none")[0], 0)

    def test_bad_drafts_change_nothing(self):
        self.new()
        self.advance(5)
        before = (self.root / "t/state.json").read_bytes()
        bad = [
            "x = [", DRAFT + "\n[stats.hp]\nmax = 99", DRAFT + "\n[[candidates]]\nid = 'x'",
            DRAFT + "\n[[endings]]\ntitle = 'x'", DRAFT.replace("fame = 1", "fame = 9"),
            DRAFT.replace("fame = 1", 'fame = "3d6"'), DRAFT.replace("npcs.monk", "npcs.lu"),
            DRAFT.replace('"tunnel_search"', '"rest"'), DRAFT.replace('difficulty = "中"', 'difficulty = "送分"'),
            DRAFT.replace('stat = "wit"\ndifficulty = "中"\n', ""), DRAFT.replace('at = "tunnel"', 'at = "moon"'),
            DRAFT.replace("weight = 3", "cost = { qi = -3 }"), DRAFT.replace("trust = 30", "trust = 99"),
            DRAFT + "\n[[events]]\ntext = 'x'\neffects = { clue = ['wound'] }",
            DRAFT.replace('intro = "渡', 'effects = { stat = { fame = 1 } }\nintro = "渡'),
            DRAFT + "\n[items]\ngem = 3", "chapter = 1", "",
        ]
        for text in bad:
            code, out = self.expand(text)
            self.assertEqual(code, 1, text[-80:])
            self.assertIn("錯誤", out)
        self.assertEqual((self.root / "t/state.json").read_bytes(), before)

    def test_scripted_genre_refuses(self):
        self.new("mystery")
        self.advance(5)
        code, out = self.expand()
        self.assertEqual(code, 1)
        self.assertIn("完整劇本", out)

    def test_story_type_and_script_are_frozen(self):
        self.new("mystery")
        with mock.patch.object(genres, "ROOT", self.root / "nowhere"):
            self.assertFalse(Save.load("t").genre.open)  # 不再依賴 genres/
        path = self.root / "t/script.json"
        path.write_text(path.read_text().replace("scripted", "open"))
        with self.assertRaises(GameError):
            Save.load("t")


class Web(Base):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def call(self, path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"} | headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode()

    def test_full_game_without_leak(self):
        g = genres.load("mystery")
        code, raw = self.call("/api/new", {"genre": "mystery", "save": "t", "name": "甲"})
        for _ in range(20):
            self.assertEqual(code, 200, raw)
            self.assertFalse(any(c["truth"] in raw for c in g.candidates))
            self.assertNotIn(Save.load("t").sealed["seed"], raw)
            game = json.loads(raw)
            self.assertEqual(len(game["options"]), 3)
            code, raw = self.call("/api/act", {"save": "t", "seq": game["seq"], "choice": "1"})
        game = json.loads(raw)
        self.assertEqual((game["phase"], len(game["candidates"])), ("guess", 4))
        code, raw = self.call("/api/guess", {"save": "t", "seq": game["seq"], "target": "none"})
        self.assertEqual(json.loads(raw)["phase"], "over")

    def test_stale_screen_and_bad_requests(self):
        self.new()
        seq = Save.load("t").state["seq"]
        self.assertEqual(self.call("/api/act", {"save": "t", "seq": seq, "choice": "1"})[0], 200)
        self.assertEqual(self.call("/api/act", {"save": "t", "seq": seq, "choice": "1"})[0], 400)
        self.assertEqual(Save.load("t").state["turn"], 1)
        self.assertEqual(self.call("/api/act", [1])[0], 400)
        self.assertEqual(self.call("/api/act", {"save": 5})[0], 400)
        self.assertEqual(self.call("/api/game?save=../x")[0], 400)
        self.assertEqual(self.call("/api/home", Origin="http://evil.example")[0], 403)
        self.assertEqual(self.call("/api/home", Host="evil.example")[0], 403)


class Browser(Base):
    def run_cmd(self, command, **body):
        return json.loads(browser.call(command, json.dumps(body)))

    def test_game_round_trips_through_files_and_prompts_do_not_leak(self):
        for name in genres.names():
            g = genres.load(name)
            out = self.run_cmd("new", genre=name, name="甲")
            save = out["view"]["save"]
            for n in range(20):
                out = self.run_cmd("act", save=save, seq=out["view"]["seq"], choice="1", files=out["files"],
                                   parts=out["parts"], chunks=out["chunks"])
                last = [h for h in out["view"]["history"] if h["type"] == "turn"][-1]
                prompt = self.run_cmd("narrate", save=save, files=out["files"], id=last["id"], earlier=["前文"])["prompt"]
                self.assertIn(last["text"], prompt)
                hidden = [c["truth"] for c in g.candidates]
                known = [c["text"] for c in out["view"]["clues"]]
                hidden += [t for c in g.clues.values() for t in c["text"].values() if t not in known]
                for text in hidden:
                    self.assertNotIn(text, prompt + json.dumps(out["view"], ensure_ascii=False))
                if n < 19:
                    self.assertIn("即興", self.run_cmd("route", save=save, files=out["files"], text="唱歌")["prompt"])
            size = len(json.dumps(out["files"], ensure_ascii=False).encode())
            self.assertLess(size, 256 * 1024 / 2, "單一存檔須遠低於雲端文件上限")

    def test_errors_and_tampering(self):
        out = self.run_cmd("new", genre="wuxia", name="甲")
        save, files = out["view"]["save"], out["files"]
        self.assertIn("過期", self.run_cmd("act", save=save, seq=99, choice="1", files=files)["error"])
        bad = files | {"state.json": files["state.json"].replace('"hp": 12', '"hp": 11')}
        self.assertIn("校驗失敗", self.run_cmd("view", save=save, files=bad)["error"])
        self.assertIn("error", self.run_cmd("view", save="../x", files=files))
        self.assertIn("error", self.run_cmd("view", save=save, files={"../x": "1"}))
        with self.assertRaises(GameError):
            api.narration_prompt(Save.load(save) if (self.root / save / "state.json").exists() else
                                 self.new()[0], 999, "", "", [])


class OpenWorld(Base):
    """沒有謎底、依地點行動的題材，以及由 Claude 續寫章節。"""
    DRAFT = {
        "chapter": {"title": "新章", "intro": "新的開場"},
        "locations": {"c2_dock": "碼頭"},
        "npcs": {"c2_fu": {"name": "阿福", "desc": "船夫", "trust": 30, "home": "c2_dock", "refuse": "他搖頭。"}},
        "actions": [{"id": "c2_row", "name": "學划船", "kind": "quest", "at": "c2_dock", "stat": "agility",
                     "difficulty": "中", "weight": 5, "once": True, "npc": "c2_fu", "ask": 10,
                     "success": {"text": "船動了。", "stat": {"agility": 1}, "trust": {"*": 5}},
                     "fail": {"text": "你落水了。", "stat": {"hp": -1}}}]}

    def chapter_end(self):
        save, g = self.new("jianghu")
        for _ in range(5):
            turns.act(save, g, g.actions["rest"])
        save.write()
        return save

    def test_actions_follow_location(self):
        save, g = self.new("jianghu")
        ids = lambda: {a["id"] for a in rules.available(save.state, g)}
        self.assertIn("town_work", ids())
        self.assertIn("chat_mo", ids())
        self.assertFalse(ids() & {"go_town", "city_horse", "chat_gu"})
        turns.act(save, g, turns.match("我要去臨江城", save.state, g))
        self.assertEqual(save.state["location"], "city")
        self.assertIn("chat_qin", ids())
        self.assertFalse(ids() & {"town_work", "chat_mo", "go_city"})

    def test_hero_creation(self):
        """選擇會改數值、來歷與提示詞；選項有錯就不留存檔。"""
        self.assertEqual(self.cli("new", "x", "jianghu")[0], 1)
        for bad in ({"art": "nope"}, {"nope": "x"}, {"art": 3}, "x"):
            with self.assertRaises(GameError):
                api.new({"genre": "jianghu", "save": "bad", "picks": bad})
        self.assertFalse((self.root / "bad").exists())
        g = genres.load("jianghu")
        base = {k: d["initial"] for k, d in g.stats.items()}
        view = api.new({"genre": "jianghu", "save": "h", "name": "阿青", "about": "怕水",
                        "picks": {"origin": "performer", "art": "fist", "temper": "quiet"}})
        save = Save.load("h")
        self.assertEqual((save.state["stats"]["speech"], save.state["stats"]["agility"]), (base["speech"] + 1, base["agility"] + 1))
        self.assertIn("戲班", view["opening"])
        self.assertIn("學會武學：拳腳", view["history"][0]["changes"])
        self.assertTrue(next(i for i in view["items"] if i["name"] == "拳腳")["skill"])
        turns.act(save, g, g.actions["rest"])
        prompt = api.narration_prompt(save, len(save.log) - 1, "", "", [])
        for word in ("怕水", "沉默寡言", "拳腳"):
            self.assertIn(word, prompt)

    def test_origin_is_judged_by_type_of_person(self):
        """選項不點名任何人物；新人物依類型套用看法，個人的 views 優先。"""
        g = genres.load("jianghu")
        # 只約束現行題材包；舊存檔附的舊版劇本仍有這種寫法，讀檔時不可擋
        self.assertFalse([o["id"] for c in g.creation for o in c["options"] if "trust" in o.get("effects", {})])
        for o in [o for c in api.creation(g) for o in c["options"]]:
            self.assertFalse([n["name"] for n in g.npcs.values() if n["name"] in o["desc"]])
        api.new({"genre": "jianghu", "save": "h", "picks": {"origin": "orphan"}})
        save = Save.load("h")
        trust = save.state["relations"]
        self.assertEqual({k: trust[k] - n["trust"] for k, n in g.npcs.items()}, {"mo": 0, "gu": 3, "qin": 0, "tu": 8, "ye": 0})
        self.assertFalse([c for c in api.view(save)["history"][0]["changes"] if "交情" in c])
        for _ in range(5):
            turns.act(save, g, g.actions["rest"])
        fu = self.DRAFT["npcs"]["c2_fu"]
        for bad in ({"tags": ["外星人"]}, {"tags": "官府"}, {"views": {"orphan": 50}}):
            with self.assertRaises(GameError):
                turns.expand(save, g, self.DRAFT | {"npcs": {"c2_fu": fu | bad}})
        self.assertIn("綠林", api.expand_prompt(save, "", []))
        turns.expand(save, g, self.DRAFT | {"npcs": {"c2_fu": fu | {"tags": ["官府"]}}})
        self.assertEqual(save.state["relations"]["c2_fu"], fu["trust"] - 5)

    def test_sword_is_key_item_until_taught(self):
        save, g = self.new("jianghu")
        bonus = lambda *bag: items.bonus(dict.fromkeys(bag, 1), g.items, "arm")
        self.assertIn("old_sword", save.state["items"])
        self.assertEqual([bonus("old_sword"), bonus("old_sword", "sword"), bonus("zhaoshui", "sword"), bonus("art_fist", "art_sword")],
                         [0, 1, 2, 1])
        learn, teach = g.actions["learn_dart"], g.actions["sword_master_it"]
        save.state["location"] = "woods"
        self.assertIn(learn, rules.available(save.state, g))
        self.assertNotIn(g.actions["use_dart"], rules.available(save.state, g))
        while "art_dart" not in save.state["items"]:
            save.state["stats"]["qi"] = 10
            turns.act(save, g, learn)
        self.assertNotIn(learn, rules.available(save.state, g))
        self.assertIn(g.actions["use_dart"], rules.available(save.state, g))
        save.state["location"], save.state["flags"] = "valley", ["sword_found"]
        while "zhaoshui" not in save.state["items"]:
            self.assertIn(teach, rules.available(save.state, g))
            turns.act(save, g, teach)
        self.assertNotIn("old_sword", save.state["items"])

    def test_small_talk_needs_no_roll(self):
        save, g = self.new("jianghu")
        for text, want in {"跟老莫聊聊天氣": "chat_mo", "跟老莫說說我的見聞": "talk_mo_true", "跟大家打招呼": "improv_chat",
                           "笑老莫的書都是編的": "talk_mo_fake", "說服掌櫃少收一點": "improv_talk"}.items():
            self.assertEqual(turns.match(text, save.state, g)["id"], want, text)
        trust = save.state["relations"]["mo"]
        for _ in range(5):
            r = turns.act(save, g, g.actions["chat_mo"])
            self.assertEqual((r["label"], r["changes"]), ("無須判定", []))
        self.assertEqual(save.state["relations"]["mo"], trust)
        turns.act(save, g, g.actions["talk_mo_true"])
        self.assertEqual(save.state["relations"]["mo"], trust + 5)
        self.assertNotIn("talk_mo_true", {a["id"] for a in rules.available(save.state, g)})
        save.state["relations"]["mo"] = 5
        r = turns.act(save, g, g.actions["chat_mo"])
        self.assertEqual((r["result"], r["changes"], save.state["relations"]["mo"]), ("refuse", [], 5))

    def test_main_story_every_route(self):
        """每一步的每條路都要能推進，走完有對應的尾聲。"""
        g = genres.load("jianghu")
        routes = [("look_mo", "look_smith"), ("ask_gu", "roster"), ("case", "old_bandits", "field"),
                  ("ask_ye", "herb_path"), ("duel", "truth", "rest")]
        for n in range(3):
            save, _ = self.new("jianghu", name=f"m{n}")
            goals = [rules.goal(save.state, g)]
            for step in routes:
                action = g.actions["sword_" + step[n % len(step)]]
                save.state["location"] = action["at"]
                save.state["relations"] = dict.fromkeys(g.npcs, 100)
                self.assertIn(action, rules.available(save.state, g))
                while rules.goal(save.state, g) == goals[-1]:
                    save.state["stats"]["hp"] = 12
                    save.state["location"] = action["at"]
                    r = turns.act(save, g, action)
                self.assertTrue(any(c.startswith("主線：") for c in r["changes"]))
                goals.append(rules.goal(save.state, g))
            self.assertEqual(len(set(goals)), 6)
            self.assertFalse([a for a in rules.available(save.state, g) if a["kind"] == "main" and a["id"] != "sword_master_it"])
            save.state["turn"] = max(10, save.state["turn"])
            save.state["phase"] = "play"
            text = turns.guess(save, g, "none")["text"]
            self.assertEqual([e["text"] in text for e in g.epilogues], [n == k for k in range(3)])

    def test_written_chapters_cannot_move_main_story(self):
        save = self.chapter_end()
        self.assertIn("不可推進", api.expand_prompt(save, "", []))
        action = self.DRAFT["actions"][0]
        for extra in ({"flag": ["sword_done"]}, {"fact": ["sword_found"]}):
            with self.assertRaises(GameError):
                turns.expand(save, save.genre, self.DRAFT | {"actions": [
                    action | {"success": {"text": "好"} | extra}]})

    def test_can_retire_without_mystery(self):
        save, g = self.new("jianghu")
        self.assertFalse(api.view(save)["has_secret"])
        with self.assertRaises(GameError):
            turns.guess(save, g, "none")
        for _ in range(g.meta["guess_from_turn"]):
            turns.act(save, g, g.actions["rest"])
        self.assertTrue(api.view(save)["can_end"])
        with self.assertRaises(GameError):
            turns.guess(save, g, "老莫")
        self.assertNotIn("真相", turns.guess(save, g, "none")["text"])

    def test_chapter_from_json(self):
        save = self.chapter_end()
        prompt = api.expand_prompt(save, "文風", ["前文"])
        self.assertIn("第 2 章", prompt)
        self.assertIn("秦昭", prompt)
        self.assertIn("極難（22）", prompt)
        view = api.expand({"save": "t", "seq": save.state["seq"], "draft": self.DRAFT})
        self.assertIsNone(view["expand"])
        self.assertIn("碼頭", view["places"])
        again = Save.load("t")
        turns.act(again, again.genre, again.genre.actions["c2_row"])
        self.assertEqual(again.state["location"], "c2_dock")
        self.assertIn("chat_c2_fu", {a["id"] for a in rules.available(again.state, again.genre)})

    def test_bad_json_changes_nothing(self):
        save = self.chapter_end()
        before = (save.dir / "state.json").read_bytes(), (save.dir / "script.json").read_bytes()
        def bad(**kw):
            return json.loads(json.dumps(self.DRAFT)) | kw
        action = self.DRAFT["actions"][0]
        for draft in (None, [], "x", 3, bad(chapter={"title": 1, "intro": "x"}), bad(actions=["x"]),
                      bad(locations={"c2_dock": 5}), bad(locations=[]), bad(facts={"f": "長" * 13000}),
                      bad(actions=[action | {"name": None}]), bad(actions=[action | {"weight": "3"}]),
                      bad(actions=[action | {"success": {"text": "好", "stat": {"arm": None}}}]),
                      bad(actions=[action | {"success": {"text": "好", "stat": {"arm": 1.5}}}]),
                      bad(actions=[action | {"ask": "高"}]), bad(actions=[action | {"when": {"chapter_min": "2"}}]),
                      bad(npcs={"c2_fu": self.DRAFT["npcs"]["c2_fu"] | {"home": "nowhere"}})):
            with self.assertRaises(GameError, msg=str(draft)[:200]):
                api.expand({"save": "t", "seq": save.state["seq"], "draft": draft})
            self.assertEqual(before, ((save.dir / "state.json").read_bytes(), (save.dir / "script.json").read_bytes()))

    def test_growth_is_slow_in_new_chapters(self):
        save = self.chapter_end()
        action = self.DRAFT["actions"][0]
        for change in ({"once": False}, {"success": {"text": "好", "stat": {"agility": 2}}}):
            with self.assertRaises(GameError):
                turns.expand(save, save.genre, self.DRAFT | {"actions": [action | change]})

    def test_endless_game_survives_cloud_storage(self):
        """300 回合、每章加寫：主文件與分段都要低於雲端上限，舊分段不可變動，提示詞不可越來越長。"""
        call = lambda c, **b: json.loads(browser.call(c, json.dumps(b)))
        out = call("new", genre="jianghu", name="甲")
        name, cloud, sizes, rng = out["view"]["save"], {}, [], random.Random(1)
        size = lambda x: len(json.dumps(x, ensure_ascii=False).encode())
        for turn in range(300):
            kept = lambda: {"save": name, "files": out["files"], "parts": out["parts"],
                            "chunks": {k: cloud[k] for v in out["parts"].values() for k in v}}
            if number := out["view"]["expand"]:
                sizes.append(len(call("draft", earlier=[], **kept())["prompt"]))
                draft = json.loads(json.dumps(self.DRAFT).replace("c2_", f"c{number}_"))
                draft["actions"] += [{"id": f"c{number}_pad", "name": "填充", "kind": "pad", "success": {"text": "字" * 1500}}]
                draft["facts"] = {f"c{number}_f": "得知一件江湖舊事，說來話長。"}
                out = call("expand", seq=out["view"]["seq"], draft=draft, **kept())
                self.assertNotIn("error", out)
                cloud |= out["chunks"]
            before = dict(cloud)
            out = call("act", seq=out["view"]["seq"], choice=str(rng.randint(1, 3)), **kept())
            cloud |= out["chunks"]
            self.assertTrue(all(cloud[k] == v for k, v in before.items()))
            self.assertLess(size(out["files"]), 200 * 1024)
        self.assertEqual(out["view"]["turn"], 300)
        self.assertEqual(out["view"]["phase"], "play")
        self.assertLess(max(map(size, cloud.values())), 200 * 1024)
        self.assertLess(len(cloud), 30)
        self.assertLess(sizes[-1], sizes[5] * 1.6)
        self.assertLessEqual(len(out["view"]["history"]), api.HISTORY)
        bad = kept()
        bad["chunks"].popitem()
        self.assertIn("error", call("view", **bad))

    def test_old_save_upgrades_to_endless(self):
        g = genres.load("jianghu")
        texts = g.texts | {"genre": g.texts["genre"].replace("endless = true", "").replace("version = 4", "").replace("[expand]", "[expand]\nmax_chapters = 12")}
        old = genres.Genre("jianghu", texts)
        save = Save.create("old", st.create(old, "甲"), secrets.draw(old, "s"), old)
        turns.start(save, old)
        for _ in range(5):
            turns.act(save, old, old.actions["rest"])
        turns.expand(save, old, self.DRAFT)
        while save.state["phase"] == "play":
            turns.act(save, save.genre, save.genre.actions["rest"])
        save.write()
        save = Save.load("old")
        self.assertIn("主線", api.view(save)["upgrade"])
        stats = dict(save.state["stats"])
        save.state["profile"] = {}
        save.write()
        self.assertEqual([c["id"] for c in api.view(save)["creation"]], ["origin", "art", "temper"])
        view = api.upgrade({"save": "old", "seq": save.state["seq"], "picks": {"origin": "hunter", "art": "blade"}})
        self.assertEqual([p["name"] for p in view["profile"]], ["山野獵戶", "刀法", "爽快直率"])
        self.assertEqual((view["phase"], view["turn"], view["total"], view["upgrade"]), ("play", 30, None, ""))
        self.assertIn("舊劍", view["goal"])
        again = Save.load("old")
        self.assertIn("c2_dock", again.genre.locations)
        self.assertEqual(again.state["stats"]["agility"], stats["agility"] + 1)
        self.assertIn("go_c2_dock", {a["id"] for a in rules.available(again.state, again.genre)})
        mystery, _ = self.new("wuxia")
        with self.assertRaises(GameError):
            turns.upgrade(mystery)


class Packs(unittest.TestCase):
    def test_engine_has_no_genre_words(self):
        source = "".join(p.read_text() for p in (genres.ROOT.parent / "engine").glob("*.py"))
        for name in genres.names():
            g = genres.load(name)
            words = [name, g.meta["name"]]
            for group in (g.npcs, g.items, g.stats):
                words += [x["name"] for x in group.values()]
            for w in words:
                self.assertNotIn(w, source)
        for name in gm.names():
            w = gm.load(name)
            for word in [name, w.meta["name"], *w.people, *w.items, *(s["name"] for s in w.stats.values())]:
                self.assertNotIn(word, source)

    def test_pack_is_solvable_and_no_single_clue_solves_it(self):
        for name in genres.names():
            g = genres.load(name)
            for clue in g.clues.values():
                values = [c["traits"][clue["trait"]] for c in g.candidates]
                self.assertTrue(all(values.count(v) >= 2 for v in values))

    def test_packs_pass_audit(self):
        for name in genres.names():
            self.assertEqual(audit.problems(audit.simulate(genres.load(name))), [], name)

    def test_scripted_pack_needs_evidence_and_backup_clues(self):
        g = genres.load("mystery")
        def broken(file, old, new):
            self.assertIn(old, g.texts[file])
            return g.texts | {file: g.texts[file].replace(old, new)}
        for texts in (broken("secrets", 'drug = "yan_drug"', ""),
                      broken("secrets", "[evidence.", "[unused."),
                      broken("content", 'fact = ["yan_drug"]', "fact = []"),
                      broken("content", 'clue = ["knot"]', "clue = []"),
                      broken("secrets", 'trait = "drug"', 'trait = "height"')):
            with self.assertRaises(GameError):
                genres.Genre("mystery", texts)

    def test_answers_are_evenly_drawn(self):
        for name in genres.names():
            g = genres.load(name)
            got = [secrets.draw(g, str(i))["answer"] for i in range(800)]
            for c in g.candidates:
                self.assertTrue(140 < got.count(c["id"]) < 260)


if __name__ == "__main__":
    unittest.main()
