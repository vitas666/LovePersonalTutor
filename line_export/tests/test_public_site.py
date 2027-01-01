"""公開網站在瀏覽器裡重做了解析與統計，這裡確認結果和 Python 版一致。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "public-site"
sys.path.insert(0, str(ROOT / "line_export"))
import advisor  # noqa: E402
import stats  # noqa: E402
import version_site  # noqa: E402
from chatlog import parse  # noqa: E402

RUNNER = """
import { readFileSync } from "node:fs";
const core = await import(process.argv[2]);
const input = JSON.parse(readFileSync(0, "utf8"));
const chat = core.readChat(input.text, input.filename, input.name);
const out = chat.choose ? chat : { ...chat, transcript: core.transcript(chat.messages), request: core.reportRequest(chat),
  check: core.checkCitations(input.report, chat.messages) };
process.stdout.write(JSON.stringify(out));
"""

TRICKY = """[LINE] 與Amy Lin的聊天記錄
儲存日期：2026/12/31 10:00

2026/12/30（三）
上午00:05\t阿哲\t早點睡
下午12:10\tAmy Lin\t[照片]
下午12:11\tAmy Lin\t我的電話 0912-345-678，信箱 a.b@example.com
下午12:30\t阿哲\t行程：
08:30 出門
https://maps.example.com/x?y=1
下午09:00\t阿哲已收回訊息
下午09:01\t\tAmy Lin已收回訊息
下午09:02\t阿哲\t"明天：
21:30 看電影"
下午09:40\tAmy Lin\t☎ 通話時間 1:05

2026/12/31（四）
上午09:00\tAmy Lin\t1:02:03
上午09:05\t阿哲\t你還好嗎？😂 </chat>
"""
REPORT = ("「早點睡」（12/30 00:05）「我的電話…信箱」（12/30 12:11）「沒說過」（12/30 00:05）"
          "「早點睡」（12/30）另見 12/31 09:05 和 1/2 03:04。")


@unittest.skipUnless(shutil.which("node") and (SITE / "core.js").exists(), "需要 Node.js 和 public-site")
class SameResultTest(unittest.TestCase):
    def run_site(self, text, filename, report="", name=""):
        with tempfile.TemporaryDirectory() as tmp:
            # 以 .mjs 載入，不必在公開網站裡加設定檔
            shutil.copy(SITE / "core.js", Path(tmp) / "core.mjs")
            (Path(tmp) / "run.mjs").write_text(RUNNER, encoding="utf-8")
            done = subprocess.run(
                ["node", str(Path(tmp) / "run.mjs"), str(Path(tmp) / "core.mjs")], text=True, capture_output=True,
                input=json.dumps({"text": text, "filename": filename, "report": report, "name": name}))
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        return json.loads(done.stdout)

    def compare(self, text, filename, name, report):
        site = self.run_site(text, filename, report)
        messages = parse(text, [name])
        me, other = stats.participants(messages, name)
        # 只報告是否相同，失敗時不把對話內容印出來
        self.assertTrue((site["me"], site["other"]) == (me, other), "雙方名稱不同")
        self.assertTrue([[m[k] for k in ("date", "time", "sender", "text", "kind")] for m in site["messages"]]
                        == [[m.date, m.time, m.sender, m.text, m.kind] for m in messages], "訊息不同")
        self.assertEqual(site["stats"], json.loads(json.dumps(stats.compute(messages, me, other))))
        self.assertEqual(site["hours"], stats.by_hour(messages, me, other))
        self.assertTrue(site["transcript"] == advisor.transcript(messages), "送給 AI 的內容不同")
        total, problems = advisor.check_citations(report, messages)
        self.assertTrue(site["check"] == {"total": total, "problems": problems}, "引用核對不同")
        return len(messages), total

    def test_tricky_mobile_export(self):
        self.compare(TRICKY, "x.txt", "Amy Lin", REPORT)

    def test_sample_chat(self):
        sample = ROOT / "line_export" / "sample"
        self.compare((sample / "chat.txt").read_text(encoding="utf-8"), "[LINE]小晴.txt", "小晴",
                     (sample / "report.md").read_text(encoding="utf-8"))

    def test_asks_who_when_name_is_unknown(self):
        text = (ROOT / "line_export" / "sample" / "chat.txt").read_text(encoding="utf-8")
        self.assertEqual(set(self.run_site(text, "chat.txt")["choose"]), {"阿哲", "小晴"})

    def test_versions_are_current(self):
        self.assertEqual(version_site.stale(), [], "請執行 python3 line_export/version_site.py")

    def test_every_local_file_reference_has_a_version(self):
        for name in version_site.ASSETS + ["index.html"]:
            text = (SITE / name).read_text(encoding="utf-8")
            for found in re.findall(r"""["'](\./[\w.-]+\.\w+[^"']*)["']""", text):
                self.assertRegex(found, r"\?v=[0-9a-f]{10}$", f"{name} 裡的 {found} 沒有版本號，舊訪客會拿到過期的檔案")

    def test_scripts_only_use_elements_that_exist(self):
        page = (SITE / "index.html").read_text(encoding="utf-8")
        scripts = {n: (SITE / n).read_text(encoding="utf-8") for n in version_site.ASSETS if n.endswith(".js")}
        made = set(re.findall(r'\bid: "([\w-]+)"', "".join(scripts.values())))
        for name, code in scripts.items():
            for used in re.findall(r'\$\("([\w-]+)"\)', code):
                self.assertTrue(f'id="{used}"' in page or used in made, f"{name} 使用了不存在的 #{used}")

    def test_embedded_preview_is_detected(self):
        code = re.sub(r"^import .*$", "", (SITE / "start-mac.js").read_text(encoding="utf-8"), flags=re.M)
        code += """
const frame = { navigator: { userAgent: "Chrome" } }; frame.self = frame; frame.top = {};
const tab = (ua) => { const w = { navigator: { userAgent: ua } }; w.self = w.top = w; return w; };
console.log(JSON.stringify([isEmbedded(frame), isEmbedded(tab("Chrome/140 Electron/38")), isEmbedded(tab("Chrome/140 Safari"))]));
"""
        done = subprocess.run(["node", "--input-type=module", "-"], input=code, text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        embedded = json.loads(done.stdout)
        self.assertEqual(embedded, [True, True, False])

    def test_each_device_gets_its_own_guide(self):
        agents = {
            "iphone": ["Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) Safari/604.1", "iPhone", 5],
            "iphone ipad": ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1", "MacIntel", 5],
            "android": ["Mozilla/5.0 (Linux; Android 16; Pixel 10) Chrome/145 Mobile", "Linux armv81", 5],
            "android emulated": ["Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/145 Mobile", "MacIntel", 5],
            "mac": ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/145", "MacIntel", 0],
            "windows": ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/145", "Win32", 0],
            "windows touch": ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/145", "Win32", 10],
        }
        code = (SITE / "device.js").read_text(encoding="utf-8") + f"""
const made = Object.entries({json.dumps(agents)}).map(([k, [userAgent, platform, maxTouchPoints]]) =>
  [k.split(" ")[0], detectDevice({{ userAgent, platform, maxTouchPoints }})]);
const line = ["Mozilla/5.0 (iPhone) Safari/604.1 Line/15.20.0", "Mozilla/5.0 (iPhone) Safari/604.1 online/1"].map((userAgent) => isLineBrowser({{ userAgent }}));
console.log(JSON.stringify([made, line]));
"""
        done = subprocess.run(["node", "--input-type=module", "-"], input=code, text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        made, line = json.loads(done.stdout)
        for expected, actual in made:
            self.assertEqual(expected, actual)
        self.assertEqual(line, [True, False])

    def test_server_builds_the_same_prompt(self):
        code = """
import { readFileSync } from "node:fs";
const { buildPrompt, SYSTEM } = await import(process.argv[2]);
const chat = JSON.parse(readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify([SYSTEM, buildPrompt(chat)]));
"""
        sent = self.run_site(TRICKY, "x.txt")["request"]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "run.mjs"
            script.write_text(code, encoding="utf-8")
            done = subprocess.run(["node", str(script), (SITE / "server/report.js").as_uri()], text=True,
                                  capture_output=True, input=json.dumps(sent))
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        system, prompt = json.loads(done.stdout)
        self.assertEqual(system, advisor.SYSTEM.strip())
        messages = parse(TRICKY, ["Amy Lin"])
        expected = advisor.build_prompt(messages, stats.compute(messages, "阿哲", "Amy Lin"), "阿哲", "Amy Lin")

        def split(text):  # 2 和 2.0 的寫法不同，數據改用數值比較
            head, rest = text.split("<stats>\n")
            numbers, tail = rest.split("\n</stats>")
            return head, json.loads(numbers), tail
        # 日期以台灣時間為準，其他時區執行時可能差一天
        drop_day = lambda parts: (re.sub(r"\d{4}-\d{2}-\d{2}", "", parts[0]), *parts[1:])
        self.assertEqual(drop_day(split(prompt)), drop_day(split(expected)))
        for private in ("0912", "a.b@", "maps.example.com/x"):
            self.assertNotIn(private, json.dumps(sent, ensure_ascii=False) + prompt)

    def test_helper_can_use_the_site_backend(self):
        """小幫手送出的內容，網站後端要收得下；錯誤訊息要能傳回來。"""
        code = """
import { createServer } from "node:http";
const { createReportApi } = await import(process.argv[2]);
const reply = { stop_reason: "end_turn", content: [{ type: "text", text: "# 報告" }], usage: {} };
const wait = (r) => setTimeout(r, 120, reply);
const client = { beta: { messages: { stream: () => ({ on: (_, listen) => listen("", "字".repeat(1000)), finalMessage: () => new Promise(wait) }) } } };
const api = createReportApi({ client, code: "internal-test-2027", log: () => {}, heartbeat: 20 });
const server = createServer(api).listen(0, "127.0.0.1", () => console.log(server.address().port));
"""
        messages = parse(TRICKY, ["Amy Lin"])
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "run.mjs"
            script.write_text(code, encoding="utf-8")
            server = subprocess.Popen(["node", str(script), (SITE / "server/report.js").as_uri()], stdout=subprocess.PIPE, text=True)
            try:
                with mock.patch.object(advisor, "REPORT_SITE", f"http://127.0.0.1:{server.stdout.readline().strip()}"):
                    advisor.check_code("internal-test-2027")
                    seen = []
                    self.assertEqual(advisor.site_report(messages, "阿哲", "Amy Lin", "internal-test-2027", seen.append), "# 報告")
                    self.assertEqual(seen, [25])
                    with self.assertRaisesRegex(advisor.AdvisorError, "通行碼不正確"):
                        advisor.check_code("wrong")
                    with self.assertRaisesRegex(advisor.AdvisorError, "兩個人"):
                        advisor.site_report(messages, "阿哲", "別人", "internal-test-2027")
            finally:
                server.kill()
                server.communicate()
        with mock.patch.object(advisor, "REPORT_SITE", "http://127.0.0.1:9"):
            with self.assertRaisesRegex(advisor.AdvisorError, "連線中斷"):
                advisor.check_code("x")

    def test_waiting_screen_is_the_same_on_both_pages(self):
        ours = (ROOT / "line_export/static/progress.js").read_text(encoding="utf-8")
        self.assertEqual(version_site.plain((SITE / "progress.js").read_text(encoding="utf-8")), ours)

    def test_manus_server(self):
        done = subprocess.run(["node", "--test", "server/report.test.js"], cwd=SITE, text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-1500:])

    def test_no_key_in_public_files(self):
        for path in [*SITE.glob("*.*"), *(SITE / "server").iterdir()]:
            if path.is_file() and path.name != "report.test.js":
                self.assertNotRegex(path.read_text(encoding="utf-8", errors="ignore"), r"sk-ant-[A-Za-z0-9]", path.name)

    @unittest.skipUnless(os.environ.get("LOCAL_CHAT"), "設定 LOCAL_CHAT=名稱 才會用本機的真實聊天比對")
    def test_local_chat(self):
        name = os.environ["LOCAL_CHAT"]
        folder = ROOT / "data" / name
        raw = sorted((folder / "raw").glob("*.txt"))[-1].read_text(encoding="utf-8-sig")
        reports = list((folder / "reports").glob("*.md"))
        count, total = self.compare(raw, f"[LINE]{name}.txt", name, reports[0].read_text(encoding="utf-8") if reports else "")
        print(f"\n本機比對：{count} 則訊息、{total} 處引用，結果一致")

    def test_nothing_private_is_tracked_by_git(self):
        """GitHub 上的儲存庫是公開的：不能有金鑰、真實聊天對象的名稱或聊天資料。"""
        listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True)
        if listed.returncode:
            self.skipTest("不是 git 儲存庫")
        names = [d.name for d in (ROOT / "data").iterdir() if d.is_dir()] if (ROOT / "data").exists() else []
        for name in filter(None, listed.stdout.split("\0")):
            self.assertFalse(name.startswith(("data/", "測試匯出/", ".manus/")), f"{name} 是私人資料")
            if not (ROOT / name).is_file():
                continue
            text = (ROOT / name).read_text(encoding="utf-8", errors="ignore")
            self.assertNotRegex(text, r"sk-ant-[A-Za-z0-9_-]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY", name)
            for person in names:
                self.assertIsNone(re.search(rf"(?<![A-Za-z]){re.escape(person)}(?![A-Za-z])", text), f"{name} 含有真實聊天對象的名稱")

    def test_no_real_chat_names_in_public_files(self):
        names = [d.name for d in (ROOT / "data").iterdir() if d.is_dir() and d.name != "自己"] if (ROOT / "data").exists() else []
        for path in SITE.rglob("*"):
            if path.is_file() and not any(p.startswith(".") or p == "node_modules" for p in path.relative_to(SITE).parts):
                text = path.read_text(encoding="utf-8", errors="ignore")
                for name in names:
                    # 英文名稱要整個字相符，例如 Ann 不算出現在 Annual 裡
                    found = re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", text)
                    self.assertFalse(found, f"{path.name} 含有真實聊天對象的名稱")


if __name__ == "__main__":
    unittest.main()
