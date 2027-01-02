"""把引擎、題材包、介面與 Pyodide 打包到 dist/，供 claude.ai artifact 發布。

用法：python3 tools/build_web.py <npm 套件 pyodide 314.0.8 解開後的資料夾>
artifact 不能從外部主機抓資料，所以 Pyodide 要跟著頁面一起放。
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "<!--BUNDLE-->"
PYODIDE = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "pyodide-lock.json")

# 遊戲用不到的大型模組，不打包以縮短下載時間
UNUSED = ("pydoc", "multiprocessing/", "xml", "email/", "http/", "unittest/", "sqlite3/", "wsgiref/", "_pyrepl/",
          "doctest", "pdb", "turtle", "tarfile", "_pydecimal", "profiling/", "smtplib", "imaplib", "ftplib", "mailbox")


def stdlib(archive: Path) -> str:
    """artifact 不供應 zip，改用純文字 JSON；瀏覽器端再組回去。"""
    with zipfile.ZipFile(archive) as z:
        files = {n: z.read(n).decode("utf-8") for n in z.namelist()
                 if not n.endswith("/") and not n.startswith(UNUSED)}
    return json.dumps(files, ensure_ascii=False)


def build() -> str:
    files = [*ROOT.glob("engine/*.py"), *ROOT.glob("genres/*/*.toml"), *ROOT.glob("genres/*/*.md"),
             *ROOT.glob("worlds/*/*.toml")]
    skip = {"web.py", "__main__.py", "audit.py"}  # 瀏覽器用不到
    bundle = {str(f.relative_to(ROOT)): f.read_text(encoding="utf-8")
              for f in sorted(files) if f.name not in skip}
    data = json.dumps(bundle, ensure_ascii=False).replace("<", "\\u003c")
    page = (ROOT / "engine/ui.html").read_text(encoding="utf-8")
    assert page.count(MARK) == 1
    return page.replace(MARK, f'<script type="application/json" id="bundle">{data}</script>')


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = ROOT / "dist"
    (out / "pyodide").mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(build(), encoding="utf-8")
    for name in PYODIDE:
        shutil.copyfile(Path(sys.argv[1]) / name, out / "pyodide" / name)
    (out / "pyodide/stdlib.json").write_text(stdlib(Path(sys.argv[1]) / "python_stdlib.zip"), encoding="utf-8")
    print(f"已產生 {out}")
