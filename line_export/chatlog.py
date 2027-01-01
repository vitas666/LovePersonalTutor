"""把 LINE 匯出的文字檔解析成訊息清單，並合併多次匯出的結果。"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field

DATE_RE = re.compile(
    r"^(\d{4})[./](\d{1,2})[./](\d{1,2})\s?"
    r"(?:星期[一二三四五六日天]|[（(](?:週|周)?[一二三四五六日天][)）])$"
)
# 電腦版：「16:21 名稱 內容」；手機版：「下午04:21<Tab>名稱<Tab>內容」
DESKTOP_RE = re.compile(r"^(上午|下午)?(\d{1,2}):(\d{2}) (.*)$")
PHONE_RE = re.compile(r"^(上午|下午)?\s?(\d{1,2}):(\d{2})\t(.*)$")
HEADER_RE = re.compile(r"^(\[LINE\]|儲存日期：)")
URL_RE = re.compile(r"https?://[^\s<>\"']+")

MEDIA = {
    "圖片": "image", "照片": "image", "影片": "video", "貼圖": "sticker",
    "語音訊息": "audio", "檔案": "file", "相簿": "album",
}


@dataclass
class Message:
    date: str
    time: str
    sender: str | None  # None 代表系統訊息
    text: str
    kind: str = "text"
    urls: list[str] = field(default_factory=list)

    def key(self) -> tuple:
        # 手機版寫「[照片]」、電腦版寫「圖片」，附件只比對種類
        body = self.text if self.kind in ("text", "system") else self.kind
        return (self.date, self.time, self.sender, body)


def _clock(period: str | None, hour: str, minute: str) -> str | None:
    h, m = int(hour), int(minute)
    if period:
        if not 1 <= h <= 12:
            # 手機版的午夜可能寫成「上午00:05」
            if not (period == "上午" and h == 0):
                return None
        h = h % 12 + (12 if period == "下午" else 0)
    return f"{h:02d}:{m:02d}" if h < 24 and m < 60 else None


def _read_desktop(rest: str, names: list[str]) -> tuple[str | None, str]:
    """電腦版用空格分隔，已知名稱優先，才能處理含空格的名稱。"""
    for name in names:
        if rest.startswith(name + " "):
            return name, rest[len(name) + 1:]
    sender, sep, body = rest.partition(" ")
    return (sender, body) if sep and sender else (None, rest)


def _read_phone(rest: str) -> tuple[str | None, str]:
    """手機版用 Tab 分隔。收回訊息等系統訊息沒有名稱，或名稱欄是空白。"""
    sender, sep, body = rest.partition("\t")
    return (sender.strip() or None, body) if sep else (None, rest)


def _unquote(text: str) -> str:
    """手機版會用引號包住多行的訊息。"""
    return text[1:-1] if "\n" in text and len(text) > 1 and text[0] == text[-1] == '"' else text


def _finish(msg: Message, phone: bool) -> Message:
    msg.text = msg.text.rstrip("\n")
    if phone:
        msg.text = _unquote(msg.text)
    if msg.sender is None:
        msg.kind = "system"
        return msg
    msg.kind = MEDIA.get(msg.text.strip().strip("[]"), "text")
    msg.urls = URL_RE.findall(msg.text)
    return msg


def parse(text: str, names: list[str] | None = None) -> list[Message]:
    """names：已知的顯示名稱。名稱含空格時必須提供，否則會在第一個空格切開。"""
    known = sorted({n for n in names or [] if n}, key=len, reverse=True)
    messages: list[Message] = []
    current: Message | None = None
    date: str | None = None
    last_time = ""

    lines = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    phone = any(PHONE_RE.match(line) for line in lines)
    line_re = PHONE_RE if phone else DESKTOP_RE
    for line in lines:
        if m := DATE_RE.match(line):
            date = f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}"
            current, last_time = None, ""
            continue
        if date is None:
            continue  # 檔案開頭的標題
        m = line_re.match(line)
        clock = _clock(m[1], m[2], m[3]) if m else None
        # 多行訊息裡也可能有「12:30 吃飯」。時間倒退時，視為上一則的內容
        if m and clock and clock >= last_time:
            sender, body = _read_phone(m[4]) if phone else _read_desktop(m[4], known)
            current = Message(date, clock, sender, body)
            messages.append(current)
            last_time = clock
        elif current is not None:
            current.text += "\n" + line
        elif line.strip() and not HEADER_RE.match(line):
            raise ValueError("日期後面出現無法辨識的格式，LINE 的匯出格式可能已改變")
    return [_finish(m, phone) for m in messages]


def spaced_names(messages: list[Message]) -> list[str]:
    """找出被空格切開的名稱。

    電腦版匯出檔用空格分隔名稱和內容，「Amy Lin 你好」會被讀成 Amy 說「Lin 你好」。
    如果某人的每一則訊息都以同一個詞開頭，那個詞就是名稱的一部分。
    """
    found = []
    for sender in {m.sender for m in messages if m.sender}:
        bodies = [m.text for m in messages if m.sender == sender]
        firsts = {b.partition(" ")[0] for b in bodies}
        if len(bodies) >= 3 and len(firsts) == 1 and all(" " in b for b in bodies):
            found.append(f"{sender} {firsts.pop()}")
    return found


def merge(old: list[Message], new: list[Message]) -> list[Message]:
    """合併新舊匯出。

    一份匯出檔涵蓋連續的日期，但頭尾兩天可能不完整，所以頭尾兩天取聯集，
    中間的日期以新檔為準，範圍以外則保留舊資料。
    """
    if not new:
        return old
    first, last = new[0].date, new[-1].date
    have = Counter(m.key() for m in new)
    keep: list[Message] = []
    for m in old:
        if first < m.date < last:
            continue
        if have[m.key()] > 0:  # 同一分鐘可能有多則相同訊息，逐則抵銷
            have[m.key()] -= 1
            continue
        keep.append(m)
    return sorted(keep + new, key=lambda m: (m.date, m.time))


def to_dicts(messages: list[Message]) -> list[dict]:
    return [asdict(m) for m in messages]


def from_dicts(items: list[dict]) -> list[Message]:
    return [Message(**i) for i in items]
