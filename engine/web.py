"""本機網頁介面。只綁定 127.0.0.1，所有變更都走跟指令相同的回合流程。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import GameError, api
from .storage import Save

PAGE = Path(__file__).with_name("ui.html")
_lock = threading.Lock()


POSTS = {"/api/new": api.new, "/api/act": api.act, "/api/use": api.use, "/api/guess": api.guess}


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
            self._run(api.home, None)
        elif url.path == "/api/game":
            self._run(lambda n: api.view(Save.load(n)), parse_qs(url.query).get("save", [""])[0])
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
