#!/usr/bin/env python3
"""LINE 聊天記錄自動儲存工具。

  python3 line_export/line_tool.py                     輸入名稱，逐一讀取
  python3 line_export/line_tool.py check
  python3 line_export/line_tool.py export "聊天室名稱"
  python3 line_export/line_tool.py import "聊天室名稱" 檔案.txt
  python3 line_export/line_tool.py report "聊天室名稱"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import advisor
import stats
from chatlog import from_dicts, merge, parse, spaced_names, to_dicts

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
SOURCE = HERE / "LineSaver.swift"
BINARY = HERE / ".build" / "LineSaver"
# LINE 會存到上次使用的資料夾，所以用獨一無二的檔名在這些位置找
SAVE_DIRS = [Path.home() / d for d in ("Desktop", "Documents", "Downloads")]
OTHER_DIRS_AFTER = 15  # 秒
LINE_TIMEOUT = 120  # 秒。正常一步約 2 到 15 秒


class ToolError(Exception):
    pass


ERRORS = (ToolError, advisor.AdvisorError, OSError, ValueError)


def build() -> Path:
    if not BINARY.exists() or BINARY.stat().st_mtime < SOURCE.stat().st_mtime:
        BINARY.parent.mkdir(exist_ok=True)
        print("正在編譯 LineSaver…", flush=True)
        r = subprocess.run(["swiftc", "-O", str(SOURCE), "-o", str(BINARY)],
                           capture_output=True, text=True)
        if r.returncode:
            raise ToolError("編譯失敗：\n" + r.stderr)
    return BINARY


def line_saver(*args: str) -> str:
    try:
        r = subprocess.run([str(build()), *args], capture_output=True, text=True, timeout=LINE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise ToolError("LINE 太久沒有回應，已停止。請確認螢幕沒有關閉、LINE 沒有開著其他視窗，再試一次。") from None
    if r.returncode:
        raise ToolError(r.stderr.strip() or "LineSaver 執行失敗")
    return r.stdout


def find_saved(stem: str, timeout: float = 60) -> Path:
    """等 LINE 寫完檔案：大小不為零，而且連續兩次檢查都沒有變。

    先只看桌面。讀取「文件」和「下載項目」時 macOS 會要求授權並停住，所以等一段時間真的沒有才去找。"""
    start, last = time.monotonic(), None
    while (waited := time.monotonic() - start) < timeout:
        for folder in SAVE_DIRS if waited > OTHER_DIRS_AFTER else SAVE_DIRS[:1]:
            for path in folder.glob(stem + "*"):
                state = (path, path.stat().st_size)
                if state[1] and state == last:
                    return path
                last = state
        time.sleep(1)
    raise ToolError(
        f"LINE 已按下儲存，但在桌面、文件、下載項目都找不到 {stem}.txt。\n"
        "請先在 LINE 手動儲存一次聊天，並把位置選在桌面，之後就會沿用。")


def chat_dir(chat: str) -> Path:
    name = re.sub(r"[/:\x00-\x1f]", "_", chat).strip()
    if name in ("", ".", ".."):
        raise ToolError("聊天室名稱無效")
    return DATA / name


def write_private(path: Path, content: str) -> None:
    """先寫暫存檔再取代，避免中斷時毀損舊資料；只有本人可讀。"""
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(content)
    tmp.replace(path)


def load(chat: str) -> list:
    store = chat_dir(chat) / "messages.json"
    if not store.exists():
        raise ToolError(f"還沒有「{chat}」的聊天記錄，請先讀取。")
    return from_dicts(json.loads(store.read_text(encoding="utf-8")))


def save_report(chat: str, text: str) -> Path:
    folder = chat_dir(chat) / "reports"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / f"諮詢報告_{datetime.now():%Y-%m-%d_%H%M%S}.md"
    write_private(path, text)
    return path


def ingest(chat: str, source: Path, names: list[str], move: bool) -> None:
    new = parse(source.read_text(encoding="utf-8-sig"), [chat, *names])
    if not new:
        raise ToolError(f"檔案裡沒有讀到任何訊息，原檔保留在：{source}")

    folder = chat_dir(chat)
    raw = folder / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for d in (DATA, folder, raw):
        d.chmod(0o700)
    kept = raw / f"{datetime.now():%Y%m%d-%H%M%S-%f}.txt"
    (shutil.move if move else shutil.copyfile)(str(source), str(kept))
    kept.chmod(0o600)

    store = folder / "messages.json"
    old = from_dicts(json.loads(store.read_text(encoding="utf-8"))) if store.exists() else []
    merged = merge(old, new)
    write_private(store, json.dumps(to_dicts(merged), ensure_ascii=False, indent=1))

    kinds = Counter(m.kind for m in merged)
    print(f"完成：{chat}")
    print(f"  這次讀到 {len(new)} 則，合併後共 {len(merged)} 則（原本 {len(old)} 則）")
    print(f"  期間 {merged[0].date} ～ {merged[-1].date}")
    print(f"  圖片 {kinds['image']}、影片 {kinds['video']}、語音 {kinds['audio']}、"
          f"連結 {sum(len(m.urls) for m in merged)}")
    print("  發言者：" + "、".join(f"{s}（{n}）" for s, n in
                                Counter(m.sender for m in merged if m.sender).most_common(6)))
    print(f"  資料：{store}")


def report(chat: str, confirmed: bool = False) -> bool:
    """產生諮詢報告。沒有得到同意就不會送出任何內容。"""
    messages = load(chat)
    me, other = stats.participants(messages, chat)
    client = advisor.connect()
    prompt = advisor.build_prompt(messages, stats.compute(messages, me, other), me, other)

    print(f"\n即將把你和「{other}」的 {len(messages)} 則訊息送到 Anthropic 的 Claude 分析。")
    print("電話、信箱和完整網址會先移除，但對話內容會完整送出，也包含對方說的話。")
    print(f"費用粗估約 US${advisor.rough_cost(prompt):.2f}，由營運者的 Claude API 帳號支付。")
    if not confirmed and input("同意送出嗎？(y/N)：").strip().lower() != "y":
        print("沒有送出任何內容。")
        return False

    print("分析中，可能需要幾分鐘", end="", flush=True)
    seen = 0

    def progress() -> None:
        nonlocal seen
        seen += 1
        if seen % 40 == 1:
            print(".", end="", flush=True)

    try:
        text, cost = advisor.request_report(client, prompt, progress)
    finally:
        print()
    text, total, problems = advisor.finish(text, messages)

    path = save_report(chat, text)
    print(f"報告完成：{path}")
    print(f"  引用 {total} 處，{problems} 處對不上；費用約 US${cost:.2f}")
    return True


def export(chat: str, names: list[str]) -> list[str]:
    """搜尋、打開並儲存聊天室。成功時回傳空清單；沒有名稱完全相同的聊天室時，回傳相近的名稱。"""
    chat_dir(chat)  # 先確認名稱可用，再操作 LINE
    stem = f"line-export-{datetime.now():%Y%m%d-%H%M%S}"
    similar = list(dict.fromkeys(line_saver("save", chat, stem).splitlines()))
    if similar:
        return similar
    saved = find_saved(stem)
    text = saved.read_text(encoding="utf-8-sig")
    names = [*names, *spaced_names(parse(text, [chat, *names]))]
    try:
        stats.participants(parse(text, [chat, *names]), chat)
    except ValueError:
        saved.unlink()  # 不保留用不到的對話
        raise ToolError(f"目前只支援一對一的聊天，而且兩個人都要說過話。「{chat}」不符合，所以沒有保留。") from None
    ingest(chat, saved, names, move=True)
    return []


def choose(query: str, similar: list[str]) -> str | None:
    """沒有完全相同的名稱時，列出相近的聊天室讓使用者選。"""
    print(f"沒有名稱完全是「{query}」的聊天室，你要找的是：")
    for i, name in enumerate(similar, 1):
        print(f"  {i}. {name}")
    answer = input("請輸入編號（直接按 Enter 取消）：").strip()
    if answer.isdecimal() and 1 <= int(answer) <= len(similar):
        return similar[int(answer) - 1]
    print("已取消。")
    return None


def read_chat(query: str, names: list[str]) -> str | None:
    """讀取聊天室並回傳名稱；使用者取消時回傳 None。"""
    print(f"正在 LINE 尋找並儲存「{query}」，請先不要操作 LINE…", flush=True)
    similar = export(query, names)
    if not similar:
        return query
    chosen = choose(query, similar)
    if chosen and export(chosen, names):
        raise ToolError(f"LINE 裡找不到「{chosen}」。")
    return chosen


def interactive(names: list[str]) -> None:
    print("輸入想讀取的 LINE 聊天對象名稱（只支援一對一）。程式會打開該聊天室，未讀訊息會變成已讀。")
    while True:
        query = input("\n名稱（直接按 Enter 結束）：").strip()
        if not query:
            return
        try:
            chat = read_chat(query, names)
            if chat:
                if input("\n要產生諮詢報告嗎？(y/N)：").strip().lower() == "y":
                    report(chat)
        except ERRORS as e:
            print(f"停止：{e}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="LINE 聊天記錄自動儲存工具")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="檢查權限與 LINE 狀態")
    for name, text in (("export", "自動儲存並整理"), ("import", "匯入已有的文字檔")):
        p = sub.add_parser(name, help=text)
        p.add_argument("chat", help="聊天對象的名稱（只支援一對一）")
        if name == "import":
            p.add_argument("file", type=Path)
        p.add_argument("--name", action="append", default=[],
                       help="含空格的顯示名稱，可重複使用")
    p = sub.add_parser("report", help="用 AI 產生諮詢報告")
    p.add_argument("chat", help="已讀取過的聊天對象")
    p.add_argument("--yes", action="store_true", help="略過送出前的確認")
    args = parser.parse_args()

    try:
        if args.command == "check":
            print(line_saver("check"), end="")
        elif args.command is None:
            interactive([])
        elif args.command == "export":
            read_chat(args.chat, args.name)
        elif args.command == "report":
            report(args.chat, args.yes)
        else:
            ingest(args.chat, args.file, args.name, move=False)
    except ERRORS as e:
        print(f"停止：{e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\n已結束。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
