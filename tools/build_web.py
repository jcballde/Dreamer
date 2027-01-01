"""把引擎、題材包與介面打包成單一網頁 dist/index.html，供 claude.ai artifact 發布。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "<!--BUNDLE-->"


def build() -> str:
    files = [*ROOT.glob("engine/*.py"), *ROOT.glob("genres/*/*.toml"), *ROOT.glob("genres/*/*.md")]
    skip = {"web.py", "__main__.py", "audit.py"}  # 瀏覽器用不到
    bundle = {str(f.relative_to(ROOT)): f.read_text(encoding="utf-8")
              for f in sorted(files) if f.name not in skip}
    data = json.dumps(bundle, ensure_ascii=False).replace("<", "\\u003c")
    page = (ROOT / "engine/ui.html").read_text(encoding="utf-8")
    assert page.count(MARK) == 1
    return page.replace(MARK, f'<script type="application/json" id="bundle">{data}</script>')


if __name__ == "__main__":
    out = ROOT / "dist/index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(build(), encoding="utf-8")
    print(f"{out}（{out.stat().st_size // 1024} KB）")
