"""瀏覽器版（Pyodide）的入口。

雲端存檔才是正本：每次呼叫都先還原整個存檔資料夾，做完再把檔案全部交回去。
"""
import json
import shutil

from . import GameError, api, genre as genres
from .storage import Save, saves_dir


def _restore(name: str, files: dict):
    Save.check_name(name)
    folder = saves_dir() / name
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for file, text in files.items():
        if file not in Save.FILES:
            raise GameError("存檔內容不正確。")
        (folder / file).write_text(text, encoding="utf-8")


def _collect(name: str) -> dict:
    return {f: (saves_dir() / name / f).read_text(encoding="utf-8") for f in Save.FILES}


def _doc(genre: str, kind: str) -> str:
    return (genres.ROOT / genre / f"{kind}.md").read_text(encoding="utf-8")


def _run(command: str, body: dict):
    if command == "home":
        return {"genres": api.home()["genres"]}
    if command != "new":
        _restore(body["save"], body["files"])
    if command in ("new", "act", "use", "guess", "expand"):
        view = getattr(api, command)(body)
        return {"view": view, "files": _collect(view["save"])}
    save = Save.load(body["save"])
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
