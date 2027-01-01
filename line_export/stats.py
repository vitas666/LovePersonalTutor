"""計算兩人對話的客觀互動數據。只算數字，不做解讀。"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import median

from chatlog import Message

GAP = timedelta(hours=4)  # 隔這麼久才回，不算入回覆時間
TOPIC_GAP = timedelta(hours=1)  # 停了這麼久才再說話，算主動開話題
CALL_RE = re.compile(r"^(?:☎\s*)?(?:通話時間\s*)?(?:(\d+):)?(\d{1,2}):(\d{2})$")


def participants(messages: list[Message], chat: str) -> tuple[str, str]:
    """回傳（使用者, 對方）。對方的顯示名稱必須等於聊天室名稱。"""
    senders = Counter(m.sender for m in messages if m.sender)
    if len(senders) != 2 or chat not in senders:
        raise ValueError(
            f"目前只能分析兩個人的聊天。「{chat}」裡的發言者是：{'、'.join(senders) or '無'}。\n"
            "如果有人的名稱含空格而被切開，請用 --name 指定完整名稱後重新匯出。")
    return next(s for s in senders if s != chat), chat


def call_seconds(m: Message) -> int | None:
    """通話紀錄在文字檔裡只有長度，例如「1:12:52」。"""
    found = CALL_RE.match(m.text.strip()) if m.kind == "text" else None
    if not found:
        return None
    h, mins, secs = int(found[1] or 0), int(found[2]), int(found[3])
    return h * 3600 + mins * 60 + secs if secs < 60 else None


def when(m: Message) -> datetime:
    return datetime.fromisoformat(f"{m.date}T{m.time}")


def by_hour(messages: list[Message], me: str, other: str) -> dict[str, list[int]]:
    """兩人各在一天的哪個小時傳訊息。"""
    hours = {me: [0] * 24, other: [0] * 24}
    for m in messages:
        if m.sender in hours:
            hours[m.sender][int(m.time[:2])] += 1
    return hours


def compute(messages: list[Message], me: str, other: str) -> dict:
    spoken = [m for m in messages if m.sender in (me, other)]
    people = (me, other)
    calls = [(m, s) for m in spoken if (s := call_seconds(m)) is not None]

    topics: Counter = Counter()
    replies: dict[str, list[float]] = defaultdict(list)
    weekly: dict[str, Counter] = defaultdict(Counter)
    previous: Message | None = None
    for m in spoken:
        now = when(m)
        quiet = now - when(previous) if previous else None
        if quiet is None or quiet >= TOPIC_GAP:
            topics[m.sender] += 1
        if quiet is not None and quiet < GAP and m.sender != previous.sender:
            replies[m.sender].append(quiet.total_seconds() / 60)
        weekly[(now - timedelta(days=now.weekday())).date().isoformat()][m.sender] += 1
        previous = m

    def each(count) -> dict[str, int]:
        return {p: count([m for m in spoken if m.sender == p]) for p in people}

    return {
        "period": [messages[0].date, messages[-1].date],
        "messages": each(len),
        # 對話停了 1 小時以上，先傳訊息的人就算主動開話題一次
        "topics_started": {p: topics[p] for p in people},
        # 只計同一段對話內的回覆，避免把睡覺、上班算進去
        "median_reply_minutes": {
            p: round(median(replies[p]), 1) if replies[p] else None for p in people},
        "photos": each(lambda ms: sum(m.kind == "image" for m in ms)),
        "calls": {
            "count": len(calls),
            "total_hours": round(sum(s for _, s in calls) / 3600, 1),
            "recorded_under": {p: sum(m.sender == p for m, _ in calls) for p in people},
        },
        "weekly_messages": {w: {p: c[p] for p in people} for w, c in sorted(weekly.items())},
    }
