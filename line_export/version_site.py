#!/usr/bin/env python3
"""發布公開網站前執行：替所有檔案網址加上版本號，並同步到 dist/。

Manus 讓瀏覽器把 .js 和 .css 快取 90 天，但首頁每次都會更新。沒有版本號時，
舊訪客會拿到「新首頁＋舊程式」而壞掉。版本號由內容算出，內容一改，網址就會跟著改。
所有檔案共用同一個版本號，才不會把同一個模組載入兩次。
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "public-site"
ASSETS = ["app.css", "app.js", "charts.js", "core.js", "device.js", "home.js", "icon.svg",
          "markdown.js", "mine.js", "progress.js", "report.html", "sample-data.json", "start.js",
          "start-mac.js", "start-phone.js", "start-windows.js", "ui.js"]
PAGES = ["index.html", "manus-routes.json"]
REFERENCE = re.compile(r"(\./(?:%s))(?:\?v=[0-9a-f]+)?(?=[\"'])" % "|".join(map(re.escape, ASSETS)))


def rendered(name: str, version: str, site: Path) -> str:
    return REFERENCE.sub(rf"\1?v={version}", (site / name).read_text(encoding="utf-8"))


def plain(text: str) -> str:
    return REFERENCE.sub(r"\1", text)


def current_version(site: Path = SITE) -> str:
    digest = hashlib.sha256()
    for name in ASSETS:
        digest.update(name.encode() + b"\0" + plain((site / name).read_text(encoding="utf-8")).encode() + b"\0")
    return digest.hexdigest()[:10]


def stale(site: Path = SITE) -> list[str]:
    """列出版本號過期、或 dist/ 沒有同步的檔案。"""
    version, problems = current_version(site), []
    for name in ASSETS + PAGES:
        text = (site / name).read_text(encoding="utf-8")
        if rendered(name, version, site) != text:
            problems.append(name)
        copy = site / "dist" / name
        if not copy.exists() or copy.read_text(encoding="utf-8") != text:
            problems.append(f"dist/{name}")
    return problems


def main() -> None:
    version = current_version()
    for name in ASSETS + PAGES:
        path = SITE / name
        text = path.read_text(encoding="utf-8")
        updated = rendered(name, version, SITE)
        if updated != text:
            path.write_text(updated, encoding="utf-8")
        (SITE / "dist").mkdir(exist_ok=True)
        shutil.copyfile(path, SITE / "dist" / name)
    print(f"版本 {version}，已同步到 dist/")


if __name__ == "__main__":
    sys.exit(main())
