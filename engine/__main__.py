"""指令入口：python3 -m engine <指令>"""
import argparse
import sys

from . import GameError, genre as genres, items, rules, secrets, state as st, turns
from .storage import Save, names


def _tag(action, genre, state):
    bits = []
    if "stat" in action:
        bonus = items.bonus(state["items"], genre.items, action["stat"])
        value = state["stats"][action["stat"]]
        bits.append(f"{genre.stats[action['stat']]['name']} {value}{f'{bonus:+d}' if bonus else ''}"
                    f"，難度：{action['difficulty']}")
    bits += [f"消耗{genre.stats[k]['name']} {v}" for k, v in action.get("cost", {}).items()]
    return f"（{'；'.join(bits)}）" if bits else ""


def _changes(lines):
    for line in lines:
        print(f"  ・{line}")


def _chapter(c):
    print(f"\n━━ 第 {c['number']} 章　{c['title']} ━━\n{c['text']}")
    _changes(c["changes"])


def show_options(save, genre):
    s = save.state
    if s["phase"] == "over":
        print("\n【本局結束】\n" + s["ending"])
        return
    candidates = "、".join(c["name"] for c in genre.candidates)
    if s["phase"] == "guess":
        print(f"\n回合已用完，請做最後的{genre.labels['guess']}（只有一次）：{candidates}；放棄請輸入 none")
        return
    print(f"\n〔第 {s['turn'] + 1}/{genre.total_turns} 回合｜{genre.locations[s['location']]}〕")
    for i, key in enumerate(s["options"], 1):
        print(f"{i}. {genre.actions[key]['name']}{_tag(genre.actions[key], genre, s)}")
    print("或直接輸入你想做的事。")
    if turns.can_guess(s, genre):
        print(f"（已可{genre.labels['guess']}，只有一次，且會直接進入結局：{candidates}）")


def show_result(r):
    print(f"\n▶ {r['action']}：{r['label']}" + (f"（{r['detail']}）" if r["detail"] else ""))
    print(r["text"])
    _changes(r["changes"])
    if r["event"]:
        print(f"\n※ {r['event']['text']}")
        _changes(r["event"]["changes"])
    if r["upkeep"]:
        print("（回合結束）")
        _changes(r["upkeep"])
    if r["chapter_end"]:
        print(f"\n【第 {r['chapter_end']} 章結束，摘要已寫入存檔】")
    if r["chapter"]:
        _chapter(r["chapter"])


def show_status(save, genre):
    s, label = save.state, genre.labels
    print(f"{s['player']}｜{genre.meta['name']}｜已完成 {s['turn']}/{genre.total_turns} 回合")
    print("數值：" + "、".join(f"{d['name']} {s['stats'][k]}/{d['max']}" for k, d in genre.stats.items()))
    print("物品：" + ("、".join(f"{genre.items[k]['name']}×{n}（{genre.items[k]['desc']}）"
                              for k, n in s["items"].items()) or "無"))
    print("人物：")
    for k, n in genre.npcs.items():
        print(f"  ・{n['name']}（{label['trust']} {s['relations'][k]}）{n['desc']}")
    print(f"{label['clue']}：" + ("" if s["clues"] else "無"))
    for k, text in s["clues"].items():
        print(f"  ・【{genre.clues[k]['name']}】{text}")
    print(f"{label['fact']}：" + ("" if s["facts"] else "無"))
    for text in s["facts"].values():
        print(f"  ・{text}")


def cmd_genres(_):
    for name in genres.names():
        g = genres.load(name)
        print(f"{name}：{g.meta['name']}（{g.total_turns} 回合）")


def cmd_list(_):
    print("\n".join(names()) or "目前沒有存檔。")


def cmd_new(args):
    g = genres.load(args.genre)
    save = Save.create(args.save, st.create(g, args.name), secrets.draw(g, args.seed))
    opening = turns.start(save, g)
    save.write(g)
    print(f"《{g.meta['name']}》\n{g.meta['opening']}")
    _chapter(opening)
    show_options(save, g)


def _open(name):
    save = Save.load(name)
    return save, genres.load(save.state["genre"])


def cmd_act(args):
    save, g = _open(args.save)
    action = turns.choose(save, g, args.choice, args.text, args.action)
    result = turns.act(save, g, action, args.text)
    save.write(g)
    show_result(result)
    show_options(save, g)


def cmd_actions(args):
    save, g = _open(args.save)
    turns._require(save, "play")
    for a in rules.available(save.state, g):
        print(f"{a['id']}：{a['name']}{_tag(a, g, save.state)}")


def cmd_use(args):
    save, g = _open(args.save)
    result = turns.use(save, g, args.item)
    save.write(g)
    print(result["text"])
    _changes(result["changes"])
    show_options(save, g)


def cmd_guess(args):
    save, g = _open(args.save)
    turns.guess(save, g, args.target)
    save.write(g)
    show_options(save, g)


def cmd_status(args):
    show_status(*_open(args.save))


def cmd_load(args):
    save, g = _open(args.save)
    show_status(save, g)
    if save.state["phase"] == "play":
        number = st.chapter(save.state, g)
        print(f"\n第 {number} 章　{g.chapters[number - 1]['title']}\n{g.chapters[number - 1]['intro']}")
    last = next((e for e in reversed(save.log) if e["type"] == "turn"), None)
    if last:
        print(f"上一回合：{last['action']}。{last['text']}")
    show_options(save, g)


def cmd_summary(args):
    save, _ = _open(args.save)
    print((save.dir / "summary.md").read_text(encoding="utf-8"))


def cmd_play(args):
    """不靠 Claude 的簡易互動模式。"""
    cmd_load(args)
    while True:
        save, g = _open(args.save)
        if save.state["phase"] == "over":
            return
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n進度已儲存。")
            return
        ns = argparse.Namespace(save=args.save, choice=None, text="", action=None)
        label = g.labels["guess"]
        try:
            if line in ("離開", "quit"):
                return
            if line in ("狀態", "status"):
                cmd_status(ns)
            elif line.startswith("使用"):
                ns.item = line[2:].strip()
                cmd_use(ns)
            elif save.state["phase"] == "guess" or line.startswith(label):
                ns.target = line.removeprefix(label).strip()
                cmd_guess(ns)
            else:
                if line.isdigit():
                    ns.choice = line
                else:
                    ns.text = line
                cmd_act(ns)
        except GameError as e:
            print(e)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python3 -m engine", description="文字 RPG 引擎")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="指令")

    def add(name, func, help, save=True):
        q = sub.add_parser(name, help=help)
        q.set_defaults(func=func)
        if save:
            q.add_argument("save", help="存檔名稱")
        return q

    add("genres", cmd_genres, "列出題材", save=False)
    add("list", cmd_list, "列出存檔", save=False)
    q = add("new", cmd_new, "開新局")
    q.add_argument("genre", help="題材名稱")
    q.add_argument("--name", default="無名", help="主角名字")
    q.add_argument("--seed", help="測試用亂數種子；知道種子就能推得答案")
    q = add("act", cmd_act, "行動一回合")
    q.add_argument("choice", nargs="?", help="選項編號 1–3")
    q.add_argument("--text", default="", help="玩家的自由輸入原文")
    q.add_argument("--as", dest="action", help="把自由輸入指定為某個行動代號")
    add("actions", cmd_actions, "列出目前可做的所有行動代號")
    add("use", cmd_use, "使用物品（不耗回合）").add_argument("item", help="物品名稱")
    add("guess", cmd_guess, "最終指認").add_argument("target", help="人名，或 none 放棄")
    add("status", cmd_status, "查看狀態")
    add("load", cmd_load, "讀檔續玩")
    add("summary", cmd_summary, "查看各章摘要")
    add("play", cmd_play, "不靠 Claude 的簡易互動模式")
    args = p.parse_args(argv)
    try:
        args.func(args)
    except GameError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
