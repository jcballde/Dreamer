import contextlib
import io
import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engine import GameError, dice, genre as genres, relations, rules, secrets, state as st, turns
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
        save = Save.create(name, st.create(g, "測試"), secrets.draw(g, seed))
        turns.start(save, g)
        save.write(g)
        return save, g


class FullGame(Base):
    def test_every_genre_plays_20_turns_from_cli(self):
        for name in genres.names():
            g = genres.load(name)
            with self.subTest(name):
                self.assertEqual(g.total_turns, 20)
                code, out = self.cli("new", name, name)
                self.assertEqual(code, 0, out)
                truths = [c["truth"] for c in g.candidates]
                for turn in range(1, 21):
                    self.assertIn("1. ", out)
                    self.assertIn("3. ", out)
                    args = [str(turn % 3 + 1)] if turn % 4 else ["--text", "我想試試別的辦法"]
                    code, out = self.cli("act", name, *args)
                    self.assertEqual(code, 0, out)
                    self.assertFalse(any(t in out for t in truths))
                    summary = (self.root / name / "summary.md").read_text()
                    self.assertEqual(summary.count("## 第"), turn // 5)
                self.assertEqual(self.cli("act", name, "1")[0], 1)
                code, out = self.cli("guess", name, g.candidates[0]["name"])
                self.assertEqual(code, 0, out)
                self.assertTrue(any(t in out for t in truths))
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
                for _ in range(20):
                    self.assertEqual(len(set(save.state["options"])), 3)
                    pool = rules.available(save.state, g)
                    action = pick.choice(pool) if n % 2 else g.actions[pick.choice(save.state["options"])]
                    seen.add(turns.act(save, g, action)["result"])
                    for k, v in save.state["stats"].items():
                        self.assertTrue(g.stats[k]["min"] <= v <= g.stats[k]["max"])
                self.assertEqual(save.state["phase"], "guess")
                self.assertEqual(json.dumps(save.sealed), before)
            self.assertEqual(seen, {"success", "fail", "refuse"})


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

    def test_pack_is_solvable_and_no_single_clue_solves_it(self):
        for name in genres.names():
            g = genres.load(name)
            for clue in g.clues.values():
                values = [c["traits"][clue["trait"]] for c in g.candidates]
                self.assertTrue(all(values.count(v) >= 2 for v in values))

    def test_answers_are_evenly_drawn(self):
        for name in genres.names():
            g = genres.load(name)
            got = [secrets.draw(g, str(i))["answer"] for i in range(800)]
            for c in g.candidates:
                self.assertTrue(140 < got.count(c["id"]) < 260)


if __name__ == "__main__":
    unittest.main()
