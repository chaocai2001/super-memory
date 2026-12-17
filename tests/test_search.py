import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from super_memory.cli import main
from super_memory.search import build_injection
from super_memory.wiki import WikiStore


class InjectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.wiki = WikiStore(Path(temp.name))

    def test_late_match_in_long_line_survives_short_and_default_budgets(self):
        self.wiki.apply_ops([dict(action="create", page="notes", content="x"*6000 + " Needle " + "y"*6000,
                                  summary="notes")], "a")
        for size in (6, 32, 128, 4000):
            with self.subTest(size=size):
                block = build_injection(self.wiki, ["irrelevant", "needle"], max_chars=size)
                self.assertLessEqual(len(block), size)
                self.assertIn("Needle", block)
        self.assertEqual(build_injection(self.wiki, "needle", max_chars=0), "")

    def test_full_pages_and_partial_pages_respect_budget(self):
        self.wiki.apply_ops([dict(action="create", page=name, content="回归测试" + name, summary=name)
                             for name in ("first", "second")], "a")
        full = build_injection(self.wiki, "回归")
        self.assertIn("回归测试first", full)
        self.assertIn("回归测试second", full)
        self.assertEqual(build_injection(self.wiki, "回归", max_chars=len(full)), full)
        for size in range(len(full)):
            self.assertLessEqual(len(build_injection(self.wiki, "回归", max_chars=size)), size)
        self.assertEqual(build_injection(self.wiki, "missing"), "")

    def test_exact_phrase_takes_priority_over_earlier_chinese_bigrams(self):
        self.wiki.apply_ops([dict(action="create", page="notes", summary="命中",
                                  content="前"*6000 + " 命中关键字 " + "后"*6000)], "a")
        for size in (5, 6, 128, 4000):
            block = build_injection(self.wiki, "命中关键字", max_chars=size)
            self.assertIn("命中关键字", block)
            self.assertLessEqual(len(block), size)

    def test_cli_counts_final_newline_in_budget(self):
        self.wiki.apply_ops([dict(action="create", page="notes", summary="notes",
                                  content="x" * 500 + " Needle " + "y" * 500)], "a")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["--wiki-dir", str(self.wiki.root), "inject", "needle", "--max-chars", "128"]), 0)
        self.assertIn("Needle", output.getvalue())
        self.assertLessEqual(len(output.getvalue()), 128)
