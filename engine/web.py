"""本機網頁介面。只綁定 127.0.0.1，所有變更都走跟指令相同的回合流程。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import GameError, genre as genres, rules, state as st, turns
from .storage import Save, names

PAGE = Path(__file__).with_name("ui.html")
_lock = threading.Lock()


def _history(save, genre) -> list[dict]:
    """把回合紀錄轉成畫面上的段落。只含已公開的內容。"""
    out = []
    for e in save.log:
        if e["type"] == "chapter":
            c = genre.chapters[e["chapter"] - 1]
            out.append({"type": "chapter", "title": f"第 {e['chapter']} 章　{c['title']}", "text": c["intro"],
                        "changes": e["changes"]})
        elif e["type"] == "turn":
            out.append({"type": "turn", "title": e["action"], "input": e["input"], "label": e["label"],
                        "result": e["result"], "detail": e["detail"], "text": e["text"],
                        "changes": e["changes"], "event": e["event"],
                        "event_changes": e["event_changes"]})
        elif e["type"] == "use":
            out.append({"type": "use", "title": f"使用{e['item']}", "text": "", "changes": e["changes"]})
    return out


def view(save) -> dict:
    """畫面需要的全部資料。這裡不可放入 save.sealed 的任何內容。"""
    g, s = save.genre, save.state
    return {
        "save": save.name, "seq": s["seq"], "title": g.meta["name"], "opening": g.meta["opening"],
        "player": s["player"], "phase": s["phase"], "turn": s["turn"], "total": g.total_turns,
        "location": g.locations[s["location"]], "labels": g.labels, "ending": s["ending"],
        "stats": [{"name": d["name"], "value": s["stats"][k], "min": d["min"], "max": d["max"]}
                  for k, d in g.stats.items()],
        "items": [{"name": g.items[k]["name"], "desc": g.items[k]["desc"], "count": n,
                   "usable": "use" in g.items[k]} for k, n in s["items"].items()],
        "npcs": [{"name": n["name"], "desc": n["desc"], "trust": s["relations"][k]}
                 for k, n in g.npcs.items()],
        "clues": [{"name": g.clues[k]["name"], "text": t} for k, t in s["clues"].items()],
        "facts": list(s["facts"].values()),
        "options": [{"name": g.actions[k]["name"], "tag": rules.tag(g.actions[k], s, g).strip("（）")}
                    for k in s["options"]],
        "candidates": [c["name"] for c in g.candidates] if turns.can_guess(s, g) else [],
        "history": _history(save, g),
    }


def home(_=None) -> dict:
    packs = [genres.load(n) for n in genres.names()]
    saves = []
    for name in names():
        try:
            save = Save.load(name)
            saves.append({"name": name, "title": save.genre.meta["name"], "player": save.state["player"],
                          "turn": save.state["turn"], "total": save.genre.total_turns,
                          "over": save.state["phase"] == "over"})
        except GameError as e:
            saves.append({"name": name, "error": str(e)})
    return {"saves": saves, "genres": [
        {"id": g.id, "name": g.meta["name"], "opening": g.meta["opening"], "turns": g.total_turns,
         "story": "開放世界" if g.open else "完整劇本"} for g in packs]}


def _text(body, key, limit=500) -> str:
    value = body.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise GameError("輸入格式錯誤，或文字太長。")
    return value.strip()


def _current(body):
    """載入存檔，並確認畫面不是舊的，避免重複送出或多個分頁互相覆蓋。"""
    save = Save.load(_text(body, "save"))
    if body.get("seq") != save.state["seq"]:
        raise GameError("畫面已過期，已為你更新到最新進度。")
    return save


def post_new(body):
    save, _ = turns.new_game(_text(body, "save"), genres.load(_text(body, "genre")),
                             _text(body, "name", 20) or "無名")
    return view(save)


def post_act(body):
    save = _current(body)
    text = _text(body, "text")
    action = turns.choose(save, save.genre, _text(body, "choice") or None, text, None)
    turns.act(save, save.genre, action, text)
    save.write()
    return view(save)


def post_use(body):
    save = _current(body)
    turns.use(save, save.genre, _text(body, "item"))
    save.write()
    return view(save)


def post_guess(body):
    save = _current(body)
    turns.guess(save, save.genre, _text(body, "target"))
    save.write()
    return view(save)


POSTS = {"/api/new": post_new, "/api/act": post_act, "/api/use": post_use, "/api/guess": post_guess}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code: int, body: bytes, kind: str):
        self.send_response(code)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; img-src data:; "
                                                    "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict):
        self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def _run(self, func, arg):
        try:
            with _lock:
                result = func(arg)
            self._json(200, result)
        except GameError as e:
            self._json(400, {"error": str(e)})

    def _local(self) -> bool:
        """擋掉其他網站借瀏覽器發來的請求。"""
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        port = self.server.server_address[1]
        ok = host in (f"127.0.0.1:{port}", f"localhost:{port}") and origin in (None, f"http://{host}")
        if not ok:
            self._json(403, {"error": "只接受本機連線。"})
        return ok

    def do_GET(self):
        if not self._local():
            return
        url = urlparse(self.path)
        if url.path == "/":
            self._send(200, PAGE.read_bytes(), "text/html")
        elif url.path == "/api/home":
            self._run(home, None)
        elif url.path == "/api/game":
            self._run(lambda n: view(Save.load(n)), parse_qs(url.query).get("save", [""])[0])
        else:
            self._json(404, {"error": "找不到頁面。"})

    def do_POST(self):
        if not self._local():
            return
        func = POSTS.get(self.path)
        if not func or self.headers.get_content_type() != "application/json":
            return self._json(404, {"error": "不支援的請求。"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(size)) if 0 < size <= 20000 else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self._json(400, {"error": "請求格式錯誤。"})
        self._run(func, body)


def serve(port: int):
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except (OSError, OverflowError) as e:
        raise GameError(f"無法使用連接埠 {port}：{e}。可用 --port 換一個。") from None
    print(f"介面已開啟：http://127.0.0.1:{server.server_address[1]}（按 Ctrl+C 結束）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已結束，進度都存好了。")
    finally:
        server.server_close()
