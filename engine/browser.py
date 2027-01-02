"""瀏覽器版（Pyodide）的入口。

雲端存檔才是正本：每次呼叫都先還原整個存檔資料夾，做完再把檔案全部交回去。
雲端單一文件有大小上限，所以只會往後加長的內容切成固定大小的分段：
寫滿的分段不再變動，以內容雜湊命名，只需存一次；沒寫滿的尾段跟著主文件走。
"""
import hashlib
import json
import os
import shutil

from . import GameError, api, genre as genres, gm
from .storage import Save, saves_dir

GROWING = ("log.jsonl", "added.jsonl")
CHUNK = 20000  # 字數


def _restore(name: str, files: dict, parts: dict, chunks: dict):
    Save.check_name(name)
    folder = saves_dir() / name
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    try:
        full = {f: "".join(chunks[k] for k in parts.get(f, [])) + text for f, text in files.items()}
        if "added.jsonl" in full:
            added = [json.loads(line) for line in full.pop("added.jsonl").splitlines()]
            wrapper = json.loads(full["state.json"])
            wrapper["body"]["added"] = added
            full["state.json"] = json.dumps(wrapper, ensure_ascii=False)
    except (KeyError, TypeError, ValueError):
        raise GameError("存檔內容不完整，請重新整理後再試。") from None
    for file, text in full.items():
        if file not in Save.FILES:
            raise GameError("存檔內容不正確。")
        (folder / file).write_text(text, encoding="utf-8")


def _collect(name: str) -> dict:
    """傳回 {files: 主文件內容, parts: 各檔的分段名稱, chunks: 分段內容}。摘要可由紀錄重建，不存雲端。"""
    files = {f: (saves_dir() / name / f).read_text(encoding="utf-8") for f in Save.FILES if f != "summary.md"}
    wrapper = json.loads(files["state.json"])
    files["added.jsonl"] = "".join(json.dumps(a, ensure_ascii=False) + "\n" for a in wrapper["body"].pop("added"))
    files["state.json"] = json.dumps(wrapper, ensure_ascii=False)
    parts, chunks = {}, {}
    for f in GROWING:
        text, parts[f] = files[f], []
        full = len(text) // CHUNK * CHUNK
        for i in range(0, full, CHUNK):
            piece = text[i:i + CHUNK]
            key = f"{f[:3]}-{i // CHUNK}-{hashlib.sha256(piece.encode()).hexdigest()[:16]}"
            parts[f].append(key)
            chunks[key] = piece
        files[f] = text[full:]
    return {"files": files, "parts": parts, "chunks": chunks}


def _doc(genre: str, kind: str) -> str:
    return (genres.ROOT / genre / f"{kind}.md").read_text(encoding="utf-8")


def _table(command: str, body: dict) -> dict:
    """主持人模式的動作。"""
    if command == "new":
        name = body.get("save") or f"web-{os.urandom(4).hex()}"
        save = gm.new(name, gm.load(body["genre"]), api.text_of(body, "name", 20) or "無名",
                      api.picks_of(body), api.text_of(body, "about", 200))
    else:
        save = Save.load(body["save"])
        if not isinstance(save.genre, gm.World):
            raise GameError("這一局不是主持人模式。")
        if command == "say":
            gm.say(save, body["seq"], body.get("kind", "say"), api.text_of(body, "text", 500), body.get("choice"))
        elif command == "grow":
            gm.grow(save, body["seq"], body["stat"])
        else:
            gm.reply(save, body["seq"], body["text"], bool(body.get("lenient")))
    return {"view": gm.view(save)} | _collect(save.name)


def _run(command: str, body: dict):
    if command == "home":
        return {"genres": gm.home() + api.home()["genres"]}
    if command != "new":
        _restore(body["save"], body["files"], body.get("parts") or {}, body.get("chunks") or {})
    if command in ("say", "reply", "grow") or (command == "new" and body["genre"] in gm.names()):
        return _table(command, body)
    if command in ("new", "act", "use", "guess", "expand", "upgrade"):
        view = getattr(api, command)(body)
        return {"view": view} | _collect(view["save"])
    save = Save.load(body["save"])
    if isinstance(save.genre, gm.World):
        return {"view": gm.view(save)} if command == "view" else {"prompt": gm.prompt(save, body.get("failed"))}
    if command == "view":
        return {"view": api.view(save)}
    if command == "route":
        return {"prompt": api.route_prompt(save, body["text"])}
    if command == "narrate":
        g = save.state["genre"]
        return {"prompt": api.narration_prompt(save, body["id"], _doc(g, "style"),
                                               _doc(g, "rules"), body["earlier"])}
    if command == "draft":
        return {"prompt": api.expand_prompt(save, _doc(save.state["genre"], "style"), body["earlier"],
                                            body.get("failed"))}
    raise GameError("不支援的請求。")


def call(command: str, body: str) -> str:
    try:
        return json.dumps(_run(command, json.loads(body)), ensure_ascii=False)
    except GameError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
