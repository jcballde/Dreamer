"""隱藏設定：開局抽定、封存、驗證。

封存只防「不小心看到」與「事後偷改」，不是加密；存心解碼的人擋不住。
"""
import base64
import hashlib
import json
import os
import random

from . import GameError


def draw(genre, seed: str | None = None) -> dict:
    """抽定答案，並把所有相關文字一起快照，之後改題材包也不影響這一局。"""
    seed = seed or os.urandom(16).hex()
    if not genre.has_secret:  # 沒有謎底的題材，仍封存亂數種子，避免重骰
        return {"seed": seed, "key": os.urandom(16).hex(), "answer": None, "truth": "", "clues": {}}
    answer = random.Random(f"{seed}:secret").choice(genre.candidates)
    return {
        "seed": seed, "key": os.urandom(16).hex(),
        "answer": answer["id"], "truth": answer["truth"],
        "clues": {k: c["text"][answer["traits"][c["trait"]]] for k, c in genre.clues.items()},
    }


def _mask(data: bytes, nonce: bytes) -> bytes:
    stream = hashlib.shake_256(nonce).digest(len(data))
    return bytes(a ^ b for a, b in zip(data, stream))


def seal(secret: dict) -> bytes:
    nonce = os.urandom(16)
    return base64.b64encode(nonce + _mask(json.dumps(secret, ensure_ascii=False).encode(), nonce))


def unseal(blob: bytes) -> dict:
    try:
        raw = base64.b64decode(blob, validate=True)
        return json.loads(_mask(raw[16:], raw[:16]))
    except ValueError:
        raise GameError("隱藏設定檔已損毀或遭更改，拒絕載入。") from None


def verify(sealed: dict, guess: str) -> bool:
    return sealed["answer"] == guess
