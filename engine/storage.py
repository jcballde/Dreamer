"""存讀檔與校驗。

寫入順序：紀錄 → 摘要 → 狀態。狀態檔以原子取代寫入，並記錄「紀錄檔應有的長度與雜湊」，
所以中途當機時，多出來的紀錄會在下次載入時捨棄，回到上一個完整回合。

開局時把題材包整份存成 script.json，之後修改題材包不影響進行中的存檔。
"""
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

from . import GameError, genre as genres, secrets

ROOT = Path(__file__).resolve().parent.parent
_NAME = re.compile(r"[\w-]{1,40}")


def saves_dir() -> Path:
    return Path(os.environ.get("DREAMER_SAVES", ROOT / "saves"))


def _path(name: str) -> Path:
    if not _NAME.fullmatch(name):
        raise GameError("存檔名稱只能用文字、數字、底線與連字號，最多 40 字。")
    return saves_dir() / name


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _mac(body: dict, key: str) -> str:
    text = json.dumps(body, ensure_ascii=False, sort_keys=True)
    return hmac.new(key.encode(), text.encode(), "sha256").hexdigest()


def _replace(path: Path, text: str):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def names() -> list[str]:
    root = saves_dir()
    return sorted(p.parent.name for p in root.glob("*/state.json")) if root.is_dir() else []


def _rebuild(name: str, texts: dict, added: list):
    """依存檔裡的劇本，還原成題材包或主持人模式的世界。"""
    if "world" in texts:
        from . import gm
        return gm.World(name, texts)
    return genres.Genre(name, texts, added)


class Save:
    FILES = ("state.json", "secret.sealed", "log.jsonl", "script.json", "summary.md")

    def __init__(self, name, state, sealed, sealed_sha, log, genre=None):
        self.name, self.state, self.sealed = name, state, sealed
        self._sealed_sha, self.log = sealed_sha, log
        self._written, self.genre = len(log), genre

    @property
    def dir(self) -> Path:
        return _path(self.name)

    @staticmethod
    def check_name(name: str):
        _path(name)

    @classmethod
    def create(cls, name: str, state: dict, sealed: dict, genre) -> "Save":
        folder = _path(name)
        try:
            folder.mkdir(parents=True)
        except FileExistsError:
            raise GameError(f"存檔「{name}」已存在，請換個名稱。") from None
        blob = secrets.seal(sealed)
        target = folder / "secret.sealed"
        target.write_bytes(blob)
        target.chmod(0o444)
        save = cls(name, state, sealed, _sha(blob), [], genre)
        save.replace_script(genre)
        return save

    def replace_script(self, genre):
        self.genre = genre
        _replace(self.dir / "script.json", json.dumps(genre.texts, ensure_ascii=False, indent=1))

    @classmethod
    def load(cls, name: str) -> "Save":
        folder = _path(name)
        try:
            wrapper = json.loads((folder / "state.json").read_text(encoding="utf-8"))
            blob = (folder / "secret.sealed").read_bytes()
            raw = (folder / "log.jsonl").read_bytes()
            script = (folder / "script.json").read_bytes()
            body, mac = wrapper["body"], wrapper["mac"]
        except FileNotFoundError:
            raise GameError(f"找不到完整的存檔「{name}」。") from None
        except (ValueError, KeyError, TypeError):
            raise GameError("存檔格式損毀，拒絕載入。") from None
        sealed = secrets.unseal(blob)
        if not hmac.compare_digest(_mac(body, sealed["key"]), str(mac)) or body["sealed_sha"] != _sha(blob):
            raise GameError("存檔校驗失敗：狀態或隱藏設定曾被引擎以外的方式更改，拒絕載入。")
        if _sha(script) != body["script_sha"]:
            raise GameError("存檔校驗失敗：本局劇本曾被更改，拒絕載入。")
        size = body["log_size"]
        if _sha(raw[:size]) != body["log_sha"]:
            raise GameError("存檔校驗失敗：回合紀錄曾被更改，拒絕載入。")
        if len(raw) > size:
            (folder / "log.jsonl").write_bytes(raw[:size])
        log = [json.loads(line) for line in raw[:size].decode().splitlines()]
        return cls(name, body["state"], sealed, body["sealed_sha"], log,
                   _rebuild(body["state"]["genre"], json.loads(script), body["added"]))

    def write(self):
        genre = self.genre
        path = self.dir / "log.jsonl"
        with path.open("ab") as f:
            for entry in self.log[self._written:]:
                f.write((json.dumps(entry, ensure_ascii=False) + "\n").encode())
        self._written = len(self.log)
        _replace(self.dir / "summary.md", genre.summary(self.state, self.log))
        raw = path.read_bytes()
        body = {"state": self.state, "sealed_sha": self._sealed_sha, "added": genre.added,
                "script_sha": _sha((self.dir / "script.json").read_bytes()),
                "log_size": len(raw), "log_sha": _sha(raw)}
        _replace(self.dir / "state.json", json.dumps(
            {"body": body, "mac": _mac(body, self.sealed["key"])}, ensure_ascii=False, indent=1))
