"""Runs xhs_search_comments.py against a local mock of the okdata API. No network, no real key, no cost."""
from __future__ import annotations

import csv
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
os.environ["NO_PROXY"] = "*"

import xhs_search_comments as tool  # noqa: E402
from mock_okdata import TEST_KEY, MockOkdata, error, ok  # noqa: E402

NOTE_IDS = [f"6a{i:022x}" for i in range(1, 5)]


def note(i: int, comments: int) -> dict:
    return {"id": NOTE_IDS[i], "url": f"https://www.xiaohongshu.com/explore/{NOTE_IDS[i]}?xsec_token=abc", "type": "normal",
            "title": f"护手霜测评 {i}", "text": f"正文 {i} @某博主", "published_at": "2026-12-10T04:00:00Z",
            "author": {"id": f"u{i}", "name": f"博主{i}"}, "metrics": {"likes": 10 * i, "comments": comments, "favorites": i, "shares": 0}}


def comment(i: int, note_id: str) -> dict:
    return {"id": f"c{i}", "post_id": note_id, "parent_id": None, "text": f"好用吗 {i}", "likes": i, "replies": 1,
            "published_at": "2026-12-11T12:00:00Z", "author": {"id": f"fan{i}", "name": f"网友{i}"}, "ip_location": "上海"}


class XhsSearchCommentsTest(unittest.TestCase):
    def setUp(self) -> None:
        pages = {None: lambda nid: ok("c", items=[comment(1, nid), comment(2, nid)], next_cursor="p2", amount="0.045"),
                 "p2": lambda nid: ok("c", items=[comment(2, nid), comment(3, nid)], next_cursor="p3", amount="0.045"),
                 "p3": lambda nid: ok("c", items=[comment(1, nid)], next_cursor="p4", amount="0.045")}
        self.api = MockOkdata({
            "/v1/xiaohongshu/search/notes": lambda q: (200, ok("s", items=[note(0, 3), note(1, 0), note(2, 40), note(3, 7)], amount="0.045")),
            "/v1/xiaohongshu/list/note_comments": lambda q: (200, pages[q.get("cursor")](q["id"])),
            "/v1/xiaohongshu/get/note": lambda q: (200, ok("n", item=note(3, 7), amount="0.045")),
        }, prices={"xiaohongshu.search.notes": "0.045", "xiaohongshu.get.note": "0.045", "xiaohongshu.list.note_comments": "0.045"})
        tool.API = self.api.url
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.api.close()
        self.tmp.cleanup()

    def run_tool(self, *argv: str, key: str = TEST_KEY) -> tuple:
        os.environ["OKDATA_API_KEY"] = key
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = tool.main([*argv, "--out", str(self.out)])
        return code, err.getvalue()

    def table(self, folder: str, name: str) -> list:
        with open(self.out / folder / f"{name}.csv", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def test_keyword_takes_the_most_commented_notes(self) -> None:
        code, log = self.run_tool("护手霜 推荐", "--notes", "2", "--sort", "popular", "--time", "week")
        self.assertEqual(code, 0, log)
        search = self.api.paid()[0]
        self.assertEqual(search["query"], {"query": "护手霜 推荐", "sort": "popular", "type": "all", "time": "week"})
        self.assertEqual([r["query"]["id"] for r in self.api.paid()[1:]], [NOTE_IDS[2], NOTE_IDS[3]])
        self.assertEqual(len(self.table("护手霜_推荐", "notes")), 4)
        comments = self.table("护手霜_推荐", "comments")
        self.assertEqual([c["note_id"] for c in comments], [NOTE_IDS[2]] * 2 + [NOTE_IDS[3]] * 2)
        self.assertEqual(comments[0]["note_title"], "护手霜测评 2")
        self.assertIn("共扣费 $0.135", log)

    def test_pick_and_comment_pages_drop_repeats(self) -> None:
        code, log = self.run_tool("护手霜", "--pick", "1", "--comment-pages", "5", "--comment-sort", "most_liked")
        self.assertEqual(code, 0, log)
        comments = self.table("护手霜", "comments")
        self.assertEqual([c["comment_id"] for c in comments], ["c1", "c2", "c3"])
        calls = [r for r in self.api.paid() if r["path"].endswith("note_comments")]
        self.assertEqual(len(calls), 3)  # page 3 held only repeats, so no page 4
        self.assertEqual({r["query"]["sort"] for r in calls}, {"most_liked"})

    def test_links_skip_the_search(self) -> None:
        code, log = self.run_tool("--url", f"https://www.xiaohongshu.com/explore/{NOTE_IDS[0]}?xsec_token=x", "--url",
                                  "【护手霜测评】 http://xhslink.com/a/AbC123 复制本条信息，打开小红书App查看")
        self.assertEqual(code, 0, log)
        paths = [r["path"] for r in self.api.paid()]
        self.assertNotIn("/v1/xiaohongshu/search/notes", paths)
        self.assertEqual(paths.count("/v1/xiaohongshu/get/note"), 1)
        self.assertEqual(self.api.paid()[0]["query"]["url"], "http://xhslink.com/a/AbC123")
        self.assertEqual(len(self.table("links", "comments")), 4)

    def test_hide_names_masks_authors_and_mentions(self) -> None:
        code, _ = self.run_tool("护手霜", "--hide-names")
        self.assertEqual(code, 0)
        notes = self.table("护手霜", "notes")
        self.assertTrue(all(n["author_name"].startswith("用户") and n["author_id"] == "" for n in notes))
        self.assertEqual(notes[0]["text"], "正文 0 @某用户")
        self.assertTrue(all(c["author_name"].startswith("用户") for c in self.table("护手霜", "comments")))

    def test_no_key_dry_run_and_budget(self) -> None:
        code, log = self.run_tool("护手霜", key="")
        self.assertEqual(code, 2)
        self.assertIn("新 key 自带 $0.20 试用额度", log)
        self.assertIn("src=gh-xiaohongshu-search-comments", log)
        code, log = self.run_tool("护手霜", "--notes", "3", "--comment-pages", "2", "--dry-run")
        self.assertIn("最多 $0.315", log)
        self.assertEqual(self.run_tool("护手霜", "--notes", "20", "--comment-pages", "10")[0], 3)
        self.assertEqual(self.api.paid(), [])

    def test_dry_run_over_budget_says_so(self) -> None:
        code, log = self.run_tool("护手霜", "--notes", "3", "--dry-run", "--budget", "0.01")
        self.assertEqual(code, 3, log)
        self.assertIn("超过了 --budget $0.01", log)
        code, log = self.run_tool("护手霜", "--notes", "3", "--budget", "0.01", key="")
        self.assertEqual(code, 2, log)
        self.assertIn("超过了 --budget $0.01", log)
        self.assertEqual(self.api.paid(), [])

    def test_budget_stops_after_the_search_and_keeps_it(self) -> None:
        code, log = self.run_tool("护手霜", "--budget", "0.05", "--comment-pages", "1", "--notes", "1", "--pick", "3")
        self.assertEqual(code, 3, log)  # search + one page could reach $0.09: refused before any call
        code, log = self.run_tool("--url", NOTE_IDS[0], "--comment-pages", "3", "--budget", "0.10")
        self.assertEqual(code, 3, log)
        self.assertEqual(self.api.paid(), [])


if __name__ == "__main__":
    unittest.main()
