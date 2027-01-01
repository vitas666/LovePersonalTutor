import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import line_tool  # noqa: E402

CHATS = ["小美", "小美麗", "登山社"]


class InteractiveTest(unittest.TestCase):
    """用假的 LineSaver 測試流程，不會操作 LINE。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.saved, self.desktop = [], root / "Desktop"
        self.desktop.mkdir()
        for target, value in (("DATA", root / "data"), ("SAVE_DIRS", [self.desktop]),
                              ("line_saver", self.fake_saver)):
            patch = mock.patch.object(line_tool, target, value)
            patch.start()
            self.addCleanup(patch.stop)
        sleep = mock.patch.object(line_tool.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def fake_saver(self, command, *args):
        chat, stem = args
        if chat not in CHATS:
            similar = [c for c in CHATS if chat in c]
            if not similar:
                raise line_tool.ToolError(f"LINE 裡找不到「{chat}」，請確認名稱。")
            return "".join(f"{c}\n" for c in similar)
        self.saved.append(chat)
        (self.desktop / f"{stem}.txt").write_text(
            f"2026.01.01 星期四\n09:00 {chat} 你好\n09:01 我 嗨\n" + ("09:02 阿明 嗨\n" if chat == "登山社" else ""), encoding="utf-8")
        return ""

    def run_with(self, *answers):
        out = io.StringIO()
        with mock.patch("builtins.input", side_effect=answers), \
                mock.patch.object(sys, "argv", ["line_tool.py"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(line_tool.main(), 0)
        return out.getvalue()

    def test_exact_name_wins_over_similar_ones(self):
        self.run_with("小美", "", "")
        self.assertEqual(self.saved, ["小美"])
        self.assertTrue((line_tool.DATA / "小美" / "messages.json").exists())
        self.assertEqual(list(self.desktop.iterdir()), [])

    def test_partial_name_lets_user_pick(self):
        self.run_with("小", "2", "n", "")
        self.assertEqual(self.saved, ["小美麗"])

    def test_single_similar_chat_still_needs_confirmation(self):
        out = self.run_with("登山", "", "")
        self.assertEqual(self.saved, [])
        self.assertIn("已取消", out)

    def test_invalid_number_cancels(self):
        self.run_with("小", "9", "")
        self.assertEqual(self.saved, [])

    def test_unknown_name_can_retry(self):
        out = self.run_with("沒有這個人", "小美麗", "n", "")
        self.assertIn("找不到", out)
        self.assertEqual(self.saved, ["小美麗"])

    def test_group_chats_are_refused_and_not_kept(self):
        out = self.run_with("登山社", "")
        self.assertIn("只支援一對一", out)
        self.assertFalse((line_tool.DATA / "登山社").exists())
        self.assertEqual(list(self.desktop.iterdir()), [])

    def test_failure_does_not_end_the_session(self):
        with mock.patch.object(line_tool, "line_saver", side_effect=[line_tool.ToolError("LINE 沒有開啟"), ""]), \
                mock.patch.object(line_tool, "find_saved", return_value=self.desktop / "x.txt"):
            (self.desktop / "x.txt").write_text("2026.01.01 星期四\n09:00 小美 你好\n09:01 我 嗨\n", encoding="utf-8")
            out = self.run_with("小美", "小美", "n", "")
        self.assertIn("LINE 沒有開啟", out)
        self.assertTrue((line_tool.DATA / "小美" / "messages.json").exists())


class FindSavedTest(unittest.TestCase):
    def test_other_folders_are_not_touched_when_the_file_is_on_the_desktop(self):
        # 讀取其他資料夾會讓 macOS 要求授權並停住
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "line-export-x.txt"
            saved.write_text("x")
            other = mock.Mock()
            with mock.patch.object(line_tool, "SAVE_DIRS", [Path(tmp), other]), mock.patch.object(line_tool.time, "sleep"):
                self.assertEqual(line_tool.find_saved("line-export-x"), saved)
            other.glob.assert_not_called()


class LineSaverTest(unittest.TestCase):
    def test_gives_up_when_line_does_not_answer(self):
        with mock.patch.object(line_tool, "build", return_value=Path("/bin/sleep")), \
                mock.patch.object(line_tool, "LINE_TIMEOUT", 0.1):
            with self.assertRaisesRegex(line_tool.ToolError, "太久沒有回應"):
                line_tool.line_saver("5")


if __name__ == "__main__":
    unittest.main()
