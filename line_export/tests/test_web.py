import contextlib
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from fastapi.testclient import TestClient

    import web
except ImportError:
    raise unittest.SkipTest("需要用 .venv 執行網頁測試") from None

import advisor  # noqa: E402
import line_tool  # noqa: E402

CHAT = "2026.12.31 星期四\n09:00 我 早安\n09:02 小美 都可以，你決定就好\n"
REPLY = ("# 報告\n「你決定就好」（12/31 09:02）\n\n<script>alert(1)</script>\n\n"
         "![x](https://evil.example/a.png) [連結](https://evil.example)\n\n|a|b|\n|-|-|\n|1|2|")


class WebTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.patch(line_tool, "DATA", self.data)
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.client = TestClient(web.app, base_url="http://127.0.0.1:8765", headers={"X-App": "1"})

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def upload(self, text=CHAT, filename="[LINE]小美.txt", name=""):
        return self.client.post("/api/chats", data={"name": name},
                                files={"file": (filename, text.encode(), "text/plain")})

    def wait(self, response):
        job = response.json()["job"]
        for _ in range(200):
            result = self.client.get(f"/api/jobs/{job}").json()
            if result["state"] != "running":
                return result
            time.sleep(0.01)
        self.fail("工作沒有完成")

    def ask_report(self, body=None):
        return self.client.post("/api/chats/小美/reports", json=body or {"consent": True, "code": "ok"})

    def test_upload_then_view(self):
        self.assertEqual(self.upload().json(), {"name": "小美"})
        chat, = self.client.get("/api/chats").json()
        self.assertEqual((chat["me"], chat["other"]), ("我", "小美"))
        self.assertGreater(self.client.get("/api/chats/小美").json()["cost"], 0)

    def test_unknown_file_name_asks_who(self):
        self.assertEqual(set(self.upload(filename="chat.txt").json()["choose"]), {"我", "小美"})
        self.assertEqual(self.upload(filename="chat.txt", name="小美").json(), {"name": "小美"})

    def test_mobile_title(self):
        mobile = ("[LINE] 與Amy Lin的聊天記錄\n儲存日期：2026/12/31 10:00\n\n2026/12/31（四）\n"
                  "上午09:00\t我\t早\n上午09:01\tAmy Lin\t嗨\n")
        self.assertEqual(self.upload(mobile, "x.txt").json(), {"name": "Amy Lin"})

    def test_my_name_with_a_space(self):
        rows = "".join(f"09:0{i} Vitas Yao 第{i}句\n09:0{i} 小美 回{i}\n" for i in range(4))
        self.upload("2026.12.31 星期四\n" + rows)
        self.assertEqual(self.client.get("/api/chats/小美").json()["me"], "Vitas Yao")

    def test_bad_files_are_explained(self):
        for text in ("隨便的文字", CHAT + "09:03 阿明 大家好\n"):
            self.assertEqual(self.upload(text).status_code, 400)
        bad = self.client.post("/api/chats", files={"file": ("a.txt", b"\xff\xfe\x00\xd8")})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.client.get("/api/chats").json(), [])

    def test_other_sites_cannot_reach_the_data(self):
        self.upload()
        rebound = self.client.get("/api/chats", headers={"Host": "evil.example"})
        self.assertEqual(rebound.status_code, 400)
        plain = TestClient(web.app, base_url="http://127.0.0.1:8765")
        self.assertEqual(plain.delete("/api/chats/小美").status_code, 403)
        self.assertEqual(plain.post("/api/chats/小美/reports", json={"consent": True}).status_code, 403)
        self.assertIn("default-src 'self'", self.client.get("/").headers["content-security-policy"])

    def test_paths_cannot_escape(self):
        self.upload()
        (self.data.parent / "secret.md").write_text("secret")
        for path in ("/api/chats/..", "/api/chats/%2e%2e",
                     "/api/chats/小美/reports/..%2f..%2f..%2fsecret.md"):
            self.assertNotIn("secret", self.client.get(path).text)
        self.client.delete("/api/chats/%2e%2e")
        self.assertTrue((self.data / "小美" / "messages.json").exists())

    def test_report_needs_consent_and_is_safe_to_show(self):
        self.upload()
        api = mock.Mock(return_value=REPLY)
        self.patch(advisor, "check_code", mock.Mock())
        self.patch(advisor, "site_report", api)
        for body in ({"other": 1}, {"consent": False}):
            self.assertEqual(self.ask_report(body).status_code, 400)
        api.assert_not_called()

        job = self.wait(self.ask_report())
        self.assertEqual((job["state"], job["unverified"]), ("done", 0))
        html = self.client.get(f"/api/chats/小美/reports/{job['report']}").json()["html"]
        self.assertIn("<table>", html)
        for unsafe in ("<script", "<img", "<a "):
            self.assertNotIn(unsafe, html)

    def test_double_click_does_not_bill_twice(self):
        self.upload()
        calls = []

        def slow(*_):
            calls.append(1)
            time.sleep(0.2)
            return REPLY

        self.patch(advisor, "check_code", mock.Mock())
        self.patch(advisor, "site_report", slow)
        first, second = self.ask_report(), self.ask_report()
        self.assertEqual(first.json(), second.json())
        self.assertEqual(self.client.delete("/api/chats/小美").status_code, 409)
        self.wait(first)
        self.assertEqual(len(calls), 1)

    def test_ai_error_reaches_the_page(self):
        self.upload()
        self.patch(advisor, "check_code", mock.Mock())
        self.patch(advisor, "site_report", mock.Mock(side_effect=advisor.AdvisorError("餘額不足")))
        job = self.wait(self.ask_report())
        self.assertEqual((job["state"], job["detail"]), ("failed", "餘額不足"))

    def test_wrong_code_never_sends_the_chat(self):
        self.upload()
        site = mock.Mock()
        self.patch(advisor, "check_code", mock.Mock(side_effect=advisor.AdvisorError("通行碼不正確。")))
        self.patch(advisor, "site_report", site)
        reply = self.ask_report({"consent": True, "code": "wrong"})
        self.assertEqual((reply.status_code, reply.json()["detail"]), (400, "通行碼不正確。"))
        site.assert_not_called()

    def test_line_is_not_touched_without_consent(self):
        saver = mock.Mock()
        self.patch(line_tool, "line_saver", saver)
        self.assertEqual(self.client.post("/api/line/export", json={"name": "小美"}).status_code, 400)
        saver.assert_not_called()

    def test_similar_names_are_returned_instead_of_guessing(self):
        self.patch(line_tool, "line_saver", mock.Mock(return_value="小美麗\n小美\n"))
        job = self.wait(self.client.post("/api/line/export", json={"name": "小", "consent": True}))
        self.assertEqual((job["state"], job["similar"]), ("done", ["小美麗", "小美"]))
        self.assertEqual(self.client.get("/api/chats").json(), [])

    def test_citation_opens_the_original_words(self):
        self.upload()
        url = "/api/chats/小美/context"
        shown = self.client.get(url, params={"month": 12, "day": 31, "time": "09:02"}).json()["messages"]
        self.assertEqual([m["text"] for m in shown if m["cited"]], ["都可以，你決定就好"])
        self.assertEqual(len(shown), 2)
        self.assertEqual(self.client.get(url, params={"month": 1, "day": 1, "time": "00:00"}).status_code, 404)

    def test_search(self):
        self.upload()
        found = self.client.get("/api/chats/小美/search", params={"q": "決定"}).json()
        self.assertEqual((found["total"], found["hits"][0]["time"]), (1, "09:02"))
        self.assertEqual(self.client.get("/api/chats/小美/search", params={"q": " "}).json()["total"], 0)

    def test_sample_is_consistent_and_separate_from_real_chats(self):
        text = (web.SAMPLE / "report.md").read_text(encoding="utf-8")
        messages = web.sample_messages()
        total, problems = advisor.check_citations(text, messages)
        self.assertGreater(total, 10)
        self.assertEqual(problems, [])
        numbers = self.client.get("/api/sample").json()["stats"]
        self.assertIn("| 訊息 | {} | {} |".format(*numbers["messages"].values()), text)
        self.assertIn("| {} 次 | {} 次 |".format(*numbers["topics_started"].values()), text)
        self.assertIn("<table>", self.client.get("/api/sample/reports/report").json()["html"])
        self.assertEqual(self.client.get("/api/chats").json(), [])

    def test_home_page_quotes_match_the_sample(self):
        script = (web.STATIC / "home.js").read_text(encoding="utf-8")
        answers = script[script.index("const ANSWERS"):script.index("export function")]
        total, problems = advisor.check_citations(answers, web.sample_messages())
        self.assertGreater(total, 3)
        self.assertEqual(problems, [])

    def test_reset_permission_only_clears_our_own_stale_grant(self):
        trusted = {"trusted": False, "running": True}
        saver = mock.Mock(side_effect=lambda *a: __import__("json").dumps(trusted))
        run = mock.Mock(return_value=mock.Mock(returncode=0))
        self.patch(line_tool, "line_saver", saver)
        self.patch(web.subprocess, "run", run)
        url, header = "/api/line/permission/reset", {"X-App": "1"}
        helper = mock.Mock(return_value=False)
        self.patch(web, "run_by_helper", helper)
        self.assertEqual(self.client.post(url, headers=header).status_code, 400)  # 不是小幫手執行的
        helper.return_value = True
        self.assertEqual(self.client.post(url, headers={"X-App": ""}).status_code, 403)  # 其他網站不能觸發
        trusted["trusted"] = True
        self.client.post(url, headers=header)
        run.assert_not_called()  # 已經生效就不清除
        trusted["trusted"] = False
        self.assertIn("已清除", self.client.post(url, headers=header).json()["detail"])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["/usr/bin/tccutil", "reset", "Accessibility", "local.lovetutor.helper"])

    def test_setup_only_reads_state(self):
        saver = mock.Mock(return_value='{"trusted": false, "running": true}')
        self.patch(line_tool, "line_saver", saver)
        self.patch(web, "LINE_APP", self.data.parent)  # 視為已安裝
        self.patch(web.sys, "platform", "darwin")
        state = self.client.get("/api/setup").json()
        self.assertEqual((state["line_running"], state["trusted"]), (True, False))
        saver.assert_called_once_with("status")

    def test_delete_removes_everything(self):
        self.upload()
        self.assertEqual(self.client.delete("/api/chats/小美").status_code, 200)
        self.assertFalse((self.data / "小美").exists())


if __name__ == "__main__":
    unittest.main()
