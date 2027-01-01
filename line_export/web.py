"""本機網頁版：上傳或自動讀取聊天、看互動數據、產生諮詢報告。

只在這台電腦上執行。對話只有在使用者同意產生報告時，才會送到戀愛家教的網站後端和 Anthropic。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

import advisor
import line_tool
import stats
from chatlog import parse, spaced_names

HOST, PORT = "127.0.0.1", 8765
STATIC = Path(__file__).resolve().parent / "static"
SAMPLE = Path(__file__).resolve().parent / "sample"
SAMPLE_NAME = "小晴"
MAX_UPLOAD = 20 * 1024 * 1024
LINE_APP = Path("/Applications/LINE.app")
HELPER_ID = "local.lovetutor.helper"

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# 只接受本機網址，防止其他網站把自己的網域指到這裡讀資料
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

# 報告來自 AI，不允許 HTML、連結和圖片，避免載入外部內容
markdown = MarkdownIt("commonmark", {"html": False}).enable("table").disable(
    ["link", "image", "autolink"])

workers = ThreadPoolExecutor(max_workers=2)
line_lock = threading.Lock()  # LINE 一次只能操作一個聊天室
jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()


@app.middleware("http")
async def protect(request: Request, call_next):
    # 其他網站無法在跨站請求加上自訂標頭，所以這能擋下偽造的寫入請求
    if request.method not in ("GET", "HEAD") and request.headers.get("x-app") != "1":
        return JSONResponse({"detail": "請從網頁操作。"}, status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(line_tool.ToolError)
@app.exception_handler(advisor.AdvisorError)
@app.exception_handler(ValueError)
async def friendly_error(_: Request, error: Exception):
    return JSONResponse({"detail": str(error)}, status_code=400)


# ---- 聊天室 ----

def chat_names() -> list[str]:
    if not line_tool.DATA.exists():
        return []
    return [d.name for d in line_tool.DATA.iterdir() if (d / "messages.json").is_file()]


def existing(name: str) -> str:
    """只接受已存在的聊天室，所以網址無法指向其他資料夾。"""
    if name not in chat_names():
        raise HTTPException(404, "找不到這個聊天室。")
    return name


def report_files(name: str) -> list[Path]:
    folder = line_tool.chat_dir(name) / "reports"
    return sorted(folder.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)


def describe(name: str, messages: list) -> dict:
    me, other = stats.participants(messages, name)
    return {"name": name, "me": me, "other": other,
            "stats": stats.compute(messages, me, other),
            "hours": stats.by_hour(messages, me, other)}


def excerpt(messages: list, month: int, day: int, time: str, around: int = 6) -> dict:
    """找出報告引用的那一則，連同前後文。"""
    stamp = f"-{month:02d}-{day:02d}"
    hits = [i for i, m in enumerate(messages) if m.date.endswith(stamp) and m.time == time]
    if not hits:
        raise HTTPException(404, "記錄裡找不到這個時間的訊息。")
    return {"messages": [
        {"date": m.date, "time": m.time, "sender": m.sender, "text": m.text, "kind": m.kind, "cited": i in hits}
        for i, m in enumerate(messages[:hits[-1] + around + 1]) if i >= hits[0] - around]}


def find_text(messages: list, query: str, limit: int = 50) -> dict:
    query = query.strip().lower()
    if not query:
        return {"total": 0, "hits": []}
    hits = [m for m in messages if m.kind == "text" and query in m.text.lower()]
    return {"total": len(hits), "hits": [
        {"date": m.date, "time": m.time, "sender": m.sender, "text": m.text} for m in hits[-limit:][::-1]]}


def summary(name: str) -> dict:
    return describe(name, line_tool.load(name)) | {
            "reports": [{"id": p.name, "created": datetime.fromtimestamp(p.stat().st_mtime).isoformat()}
                        for p in report_files(name)]}


@app.get("/api/status")
def status():
    # 小幫手用 ai_ready 這個欄位確認回應的是戀愛家教，不能移除
    return {"ai_ready": True, "line_available": sys.platform == "darwin" and LINE_APP.exists()}


@app.get("/api/chats")
def list_chats():
    chats = []
    for name in chat_names():
        try:
            chats.append(summary(name))
        except ValueError as e:  # 例如群組
            chats.append({"name": name, "error": str(e)})
    return sorted(chats, key=lambda c: c.get("stats", {}).get("period", ["", ""])[1], reverse=True)


@app.get("/api/chats/{name}")
def get_chat(name: str):
    detail = summary(existing(name))
    messages = line_tool.load(name)
    prompt = advisor.build_prompt(messages, detail["stats"], detail["me"], detail["other"])
    return detail | {"cost": round(advisor.rough_cost(prompt), 2)}


@app.delete("/api/chats/{name}")
def delete_chat(name: str):
    with jobs_lock:
        if any(j["state"] == "running" and j.get("chat") == name for j in jobs.values()):
            raise HTTPException(409, "正在處理這個聊天室，請等完成後再刪除。")
        shutil.rmtree(line_tool.chat_dir(existing(name)))
    return {"deleted": name}


@app.get("/api/chats/{name}/context")
def chat_context(name: str, month: int, day: int, time: str):
    return excerpt(line_tool.load(existing(name)), month, day, time)


@app.get("/api/chats/{name}/search")
def chat_search(name: str, q: str = ""):
    return find_text(line_tool.load(existing(name)), q)


# ---- 範例：虛構的對話，讓第一次來的人先看成果 ----

def sample_messages() -> list:
    return parse((SAMPLE / "chat.txt").read_text(encoding="utf-8"), [SAMPLE_NAME])


@app.get("/api/sample")
def sample_chat():
    return describe(SAMPLE_NAME, sample_messages()) | {"sample": True, "cost": 0, "reports": [
        {"id": "report", "created": "2026-11-30T10:00:00"}]}


@app.get("/api/sample/reports/report")
def sample_report():
    text, _, _ = advisor.finish((SAMPLE / "report.md").read_text(encoding="utf-8").strip(), sample_messages())
    return {"html": markdown.render(text)}


@app.get("/api/sample/context")
def sample_context(month: int, day: int, time: str):
    return excerpt(sample_messages(), month, day, time)


@app.get("/api/sample/search")
def sample_search(q: str = ""):
    return find_text(sample_messages(), q)


def guess_name(filename: str, text: str) -> str:
    """從檔名「[LINE]小美.txt」或手機版標題「[LINE] 與小美的聊天記錄」猜對方名稱。"""
    first = text.lstrip("\ufeff").split("\n", 1)[0].strip()
    for candidate in (first, re.sub(r"\.txt$", "", filename, flags=re.I)):
        if m := re.match(r"^\[LINE\]\s*(.+)$", candidate):
            inner = re.match(r"^與(.+)的聊天(?:記錄|紀錄)?$", m[1].strip())
            return (inner[1] if inner else m[1]).strip()
    return ""


@app.post("/api/chats")
def upload_chat(file: UploadFile = File(), name: str = Form("")):
    raw = file.file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "檔案超過 20 MB。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "這不是 LINE 匯出的文字檔。") from None

    name = name.strip() or guess_name(file.filename or "", text)
    names = [name] + spaced_names(parse(text, [name]))
    senders = Counter(m.sender for m in parse(text, names) if m.sender)
    if not senders:
        raise HTTPException(400, "檔案裡沒有讀到訊息。請確認是 LINE「傳送聊天記錄」或「儲存聊天」產生的文字檔。")
    if len(senders) != 2:
        raise HTTPException(400, f"目前只能分析兩個人的聊天，這個檔案裡有 {len(senders)} 位發言者。")
    if name not in senders:
        return {"choose": list(senders)}  # 請使用者指出哪一位是對方

    with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8") as tmp:
        tmp.write(text)
        tmp.flush()
        line_tool.ingest(name, Path(tmp.name), names, move=False)
    return {"name": line_tool.chat_dir(name).name}


# ---- 背景工作 ----

def start_job(chat: str, work) -> dict:
    with jobs_lock:
        for job_id, job in jobs.items():
            if job["state"] == "running" and job["chat"] == chat:
                return {"job": job_id}  # 重複點按時沿用同一個工作，不重複計費
        job_id = uuid.uuid4().hex
        jobs[job_id] = {"state": "running", "chat": chat}

    def run():
        try:
            result = {"state": "done", **work(lambda percent: jobs[job_id].update(progress=percent))}
        except line_tool.ERRORS as e:
            result = {"state": "failed", "detail": str(e)}
        except Exception:
            result = {"state": "failed", "detail": "發生未預期的錯誤，請看終端機的訊息。"}
            jobs[job_id] |= result
            raise
        jobs[job_id] |= result

    workers.submit(run)
    return {"job": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "找不到這個工作。程式可能重新啟動過。")
    return jobs[job_id]


class Consent(BaseModel):
    consent: bool = False


class ReportRequest(Consent):
    code: str = ""


@app.post("/api/chats/{name}/reports")
def create_report(name: str, body: ReportRequest):
    existing(name)
    if body.consent is not True:
        raise HTTPException(400, "需要先同意把對話送到 Claude。")
    advisor.check_code(body.code)

    def work(progress):
        messages = line_tool.load(name)
        me, other = stats.participants(messages, name)
        text = advisor.site_report(messages, me, other, body.code, progress)
        text, total, bad = advisor.finish(text, messages)
        path = line_tool.save_report(name, text)
        return {"report": path.name, "citations": total, "unverified": bad}

    return start_job(name, work)


@app.get("/api/chats/{name}/reports/{report}")
def get_report(name: str, report: str):
    for path in report_files(existing(name)):
        if path.name == report:
            return {"html": markdown.render(path.read_text(encoding="utf-8"))}
    raise HTTPException(404, "找不到這份報告。")


# ---- 自動操作 LINE（僅限 Mac） ----

class LineExport(Consent):
    name: str


def run_by_helper() -> bool:
    """由小幫手啟動時，macOS 的權限才算在小幫手名下。"""
    parent = subprocess.run(["/bin/ps", "-o", "comm=", "-p", str(os.getppid())], capture_output=True, text=True)
    return parent.stdout.strip().endswith("/LoveTutor")


@app.get("/api/setup")
def setup():
    """開始前的檢查，只讀取狀態，不會操作 LINE。"""
    state = status() | {"line_running": False, "trusted": False, "helper": run_by_helper()}
    if state["line_available"]:
        found = json.loads(line_tool.line_saver("status"))
        state |= {"line_running": found["running"], "trusted": found["trusted"]}
    return state


@app.post("/api/line/permission")
def line_permission():
    """讓 macOS 跳出授權提示。權限只能由使用者自己在系統設定開啟。"""
    try:
        return {"detail": line_tool.line_saver("check").strip()}
    except line_tool.ToolError as e:
        return {"detail": str(e)}


@app.post("/api/line/permission/reset")
def reset_permission():
    """清除小幫手自己的舊授權，再請 macOS 重新詢問。小幫手更新後，舊授權會失效但設定裡仍顯示開啟。

    只會移除權限，不會開啟任何權限；開啟仍要使用者自己在系統設定操作。"""
    if not run_by_helper():
        raise HTTPException(400, "目前不是由小幫手執行，不能重設它的權限。")
    if json.loads(line_tool.line_saver("status"))["trusted"]:
        return {"detail": "權限已經生效，不需要重設。"}
    done = subprocess.run(["/usr/bin/tccutil", "reset", "Accessibility", HELPER_ID], capture_output=True, text=True)
    if done.returncode:
        raise HTTPException(500, "沒有成功清除舊權限。請在系統設定選取「戀愛家教」，按「−」移除。")
    line_permission()
    return {"detail": "舊權限已清除。請在 macOS 跳出的視窗按「打開系統設定」，開啟「戀愛家教」，這一頁會自動更新。"}


@app.post("/api/line/export")
def line_export(body: LineExport):
    if body.consent is not True:
        raise HTTPException(400, "需要先同意操作 LINE。")
    line_tool.chat_dir(body.name)

    def work(_):
        with line_lock:
            similar = line_tool.export(body.name, [])
        return {"similar": similar} if similar else {"name": line_tool.chat_dir(body.name).name}

    return start_job(body.name, work)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


def main() -> None:
    url = f"http://{HOST}:{PORT}"
    with socket.socket() as probe:
        if probe.connect_ex((HOST, PORT)) == 0:
            print(f"網頁版已經在執行，請直接打開 {url}。\n"
                  "如果打開的不是聊天諮詢，代表有其他程式佔用這個位置。")
            webbrowser.open(url)
            return
    print(f"網頁版已開啟：{url}\n保持這個視窗開著；要結束時按 Control + C。", flush=True)
    if "--no-open" not in sys.argv:
        threading.Timer(1, webbrowser.open, [url]).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
