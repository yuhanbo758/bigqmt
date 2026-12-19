# -*- coding: utf-8 -*-
"""原生文档的本地导航与 Python 3.12 示例回归。"""
import importlib.util
from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
GUIDE = ROOT / "references" / "native-bridge.md"


def load_client(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NavigationTests(unittest.TestCase):
    def test_index_covers_topics(self):
        index = (DOCS / "索引.md").read_text("utf-8")
        for topic in DOCS.glob("*.md"):
            if topic.name != "索引.md":
                self.assertIn("](" + topic.name + ")", index)

    def test_packaged_links_and_headings(self):
        pages = [ROOT / "SKILL.md", *DOCS.glob("*.md"), *(ROOT / "references").glob("*.md")]
        for page in pages:
            for link in re.findall(r"\]\(([^)]+)\)", page.read_text("utf-8")):
                if "://" in link:
                    continue
                with self.subTest(page=page.name, link=link):
                    name, _, anchor = link.partition("#")
                    target = (page.parent / name).resolve() if name else page
                    self.assertTrue(target.is_relative_to(ROOT) and target.is_file())
                    if anchor:
                        headings = re.findall(r"^#+ (.+)$", target.read_text("utf-8"), re.M)
                        self.assertIn(anchor, headings)


class ExampleTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.socket", "sqlite3.connect"):
            guard = mock.patch(name, side_effect=AssertionError(name))
            guard.start()
            self.addCleanup(guard.stop)
        # 按技能内真实客户端的签名建立替身，示例不得创建真实连接。
        quotes = load_client(ROOT / "scripts" / "guoxin_quotes.py")
        standard = load_client(ROOT / "assets" / "standard_bridge" / "bridge_client.py")
        self.quote = mock.create_autospec(quotes.QuoteClient)
        self.bridge = mock.create_autospec(standard.BridgeClient)
        modules = {"guoxin_quotes": SimpleNamespace(QuoteClient=self.quote),
                   "bridge_client": SimpleNamespace(BridgeClient=self.bridge)}
        self.examples = {}
        blocks = re.findall(r"\x60{3}python\n(.*?)\n\x60{3}", GUIDE.read_text("utf-8"), re.S)
        self.assertEqual(len(blocks), 3)
        with mock.patch.dict(sys.modules, modules):
            for block in blocks:
                exec(compile(block, str(GUIDE), "exec"), self.examples)
        self.code = "600000.SH"
        self.day = "20261218"

    def test_native_empty_and_missing(self):
        context = mock.Mock()
        valid = SimpleNamespace(empty=False)
        context.get_market_data_ex.return_value = {
            self.code: valid, "000001.SZ": SimpleNamespace(empty=True)}
        codes = [self.code, self.code, "000001.SZ", "600001.SH"]
        read = self.examples["read_native_day"]
        frames, missing = read(context, codes, self.day)
        self.assertEqual(frames, {self.code: valid})
        self.assertEqual(missing, codes[2:])
        params = context.get_market_data_ex.call_args.kwargs
        self.assertEqual(params["stock_code"], codes[1:])
        self.assertIs(params["subscribe"], False)
        self.assertIs(params["fill_data"], False)
        with self.assertRaises(ValueError):
            read(context, codes, "20260230")

    def test_guoxin_read_only_and_repair(self):
        client = self.quote.return_value
        read = self.examples["guoxin_minutes"]
        client.history.return_value = {"data": [], "minute_quality": {self.code: ["gap"]}}
        self.assertEqual(read(self.code, self.day), ({"1m": []}, {self.code: ["gap"]}))
        client.backfill.assert_not_called()
        client.backfill.return_value = {"verified": False, "state": "submitted", "after": {}}
        with self.assertRaises(RuntimeError):
            read(self.code, self.day, repair=True)
        client.backfill.assert_called_once_with(self.code, self.day, period="both", wait=30)
        data = {"1m": [{"close": 1}], "5m": [{"close": 1}]}
        client.backfill.return_value = {"verified": True, "after": {}, "data": data}
        self.assertEqual(read(self.code, self.day, repair=True), (data, {}))

    def test_standard_read_only(self):
        client = self.bridge.return_value
        result = self.examples["standard_minutes"](self.code, self.day)
        self.assertIs(result, client.history_data.return_value)
        client.health.assert_called_once_with(["market_data"])
        params = client.history_data.call_args.kwargs
        self.assertEqual(params["start_time"], self.day + "090000")
        self.assertIs(params["fill_data"], False)
        self.assertIs(params["subscribe"], False)
        self.quote.assert_not_called()
