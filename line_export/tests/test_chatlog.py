import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from chatlog import from_dicts, merge, parse, to_dicts  # noqa: E402

PC = """2026.01.01 星期四
09:05 小明 早安
09:06 Amy Lin 圖片
09:06 Amy Lin 圖片
09:07 Amy Lin 行程：
08:30 出門
12:00 看 https://example.com/a?b=1

記得帶傘
21:00 小明已收回訊息。

2026.01.02 星期五
00:03 小明 晚安
"""

MOBILE = """[LINE] 與Amy Lin的聊天記錄
儲存日期：2026/01/02 10:00

2026/01/01（四）
上午09:05\t小明\t早安
下午12:10\tAmy Lin\t[照片]
下午09:00\t小明已收回訊息
"""


class ParseTest(unittest.TestCase):
    def test_pc(self):
        m = parse(PC, ["Amy Lin"])
        self.assertEqual([x.kind for x in m[:3]], ["text", "image", "image"])
        self.assertEqual((m[1].sender, m[1].date, m[1].time), ("Amy Lin", "2026-01-01", "09:06"))
        self.assertIn("08:30 出門", m[3].text)  # 時間倒退，屬於上一則
        self.assertEqual(m[-2].kind, "system")
        self.assertEqual((m[-1].date, m[-1].time), ("2026-01-02", "00:03"))
        self.assertEqual(sum(x.date == "2026-01-02" for x in m), 1)

    def test_urls(self):
        urls = [u for x in parse(PC, ["Amy Lin"]) for u in x.urls]
        self.assertEqual(urls, ["https://example.com/a?b=1"])

    def test_name_with_space_needs_hint(self):
        self.assertEqual(parse(PC)[1].sender, "Amy")

    def test_mobile(self):
        m = parse(MOBILE)
        self.assertEqual([x.time for x in m], ["09:05", "12:10", "21:00"])
        self.assertEqual([x.sender for x in m], ["小明", "Amy Lin", None])
        self.assertEqual(m[1].kind, "image")

    def test_phone_lines_without_a_name_are_system_messages(self):
        m = parse("[LINE] 與小晴的聊天\n儲存日期：2026/12/31 10:00\n\n2026/12/30（三）\n"
                  "08:05\t阿哲\t早安\n08:06\t小晴\t早\n08:07\t\t小晴已收回訊息\n下午 9:00\t小晴已收回訊息\n")
        self.assertEqual([x.sender for x in m], ["阿哲", "小晴", None, None])
        self.assertEqual({x.sender for x in m if x.sender}, {"阿哲", "小晴"})
        self.assertEqual([x.kind for x in m], ["text", "text", "system", "system"])

    def test_phone_multi_line_message(self):
        m = parse('2026/12/30（三）\n上午08:05\t阿哲\t"行程：\n12:30 吃飯\n13:00 看展"\n上午08:06\t小晴\t"好"\n')
        self.assertEqual([x.text for x in m], ["行程：\n12:30 吃飯\n13:00 看展", '"好"'])  # 只有多行的引號才是 LINE 加的

    def test_date_like_text_is_not_a_date(self):
        m = parse("2026.01.01 星期四\n09:00 小明 放假日\n2026.02.16 除夕\n")
        self.assertEqual(len(m), 1)
        self.assertIn("除夕", m[0].text)

    def test_unknown_format_is_an_error(self):
        with self.assertRaises(ValueError):
            parse("2026.01.01 星期四\nsomething new\n")


class MergeTest(unittest.TestCase):
    def day(self, d, *rows):
        return f"2026.01.{d:02d} 星期四\n" + "".join(f"{r}\n" for r in rows)

    def test_same_export_twice_adds_nothing(self):
        m = parse(PC, ["Amy Lin"])
        self.assertEqual(to_dicts(merge(m, m)), to_dicts(m))

    def test_partial_days_are_unioned(self):
        old = parse(self.day(1, "09:00 A 一", "10:00 B 二") + self.day(2, "09:00 A 三"))
        new = parse(self.day(1, "10:00 B 二") + self.day(2, "09:00 A 三", "11:00 B 四"))
        self.assertEqual([m.text for m in merge(old, new)], ["一", "二", "三", "四"])

    def test_importing_an_older_file_keeps_newer_messages(self):
        old = parse(self.day(3, "09:00 A 新"))
        new = parse(self.day(1, "09:00 A 舊"))
        self.assertEqual([m.text for m in merge(old, new)], ["舊", "新"])

    def test_empty_export_does_not_erase(self):
        old = parse(self.day(1, "09:00 A 一"))
        self.assertEqual(merge(old, []), old)

    def test_round_trip(self):
        m = parse(PC, ["Amy Lin"])
        self.assertEqual(from_dicts(to_dicts(m)), m)


if __name__ == "__main__":
    unittest.main()
