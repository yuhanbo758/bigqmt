"""默认只读，补线仅允许显式的本机请求。不连接真实模型。"""
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlsplit

spec = importlib.util.spec_from_file_location("quotes", Path(__file__).resolve().parents[1] / "scripts" / "guoxin_quotes.py")
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)
CODE = "000300.SH"


def response(**payload):
    body = dict(status="success", source="guoxin.iquant", version=1)
    body.update(payload)
    return io.BytesIO(json.dumps(body).encode())


def health():
    return response(ready=True, paths=["/batch_ticks", "/quotes/history"])


class GuoxinTests(unittest.TestCase):
    def setUp(self):
        self.client = q.QuoteClient()
        self.client.opener.open = self.open = mock.Mock()

    def test_pure_get_and_partial(self):
        self.open.side_effect = [health(), response(data={}, missing=[CODE])]
        self.assertEqual(self.client.batch(CODE)["missing"], [CODE])
        requests = [call.args[0] for call in self.open.call_args_list]
        self.assertEqual([urlsplit(r.full_url).path for r in requests], ["/quote_health", "/batch_ticks"])
        self.assertTrue(all(r.method == "GET" and r.host == "127.0.0.1:1690" for r in requests))
        self.assertTrue(all(not r.headers for r in requests))

    def test_legacy_unavailable_no_fallback(self):
        self.open.side_effect = HTTPError("test", 404, "", {}, io.BytesIO())
        with self.assertRaisesRegex(q.QuoteError, "模型版本"):
            self.client.history(CODE)
        self.open.assert_called_once()

    def test_reject_wrong_service_disabled_and_missing_paths(self):
        for item in (response(source="qmt_bridge_standard"), response(ready=False),
                     response(ready=True, paths=[]), response(version=True)):
            self.open.reset_mock()
            self.open.return_value = item
            with self.assertRaises(q.QuoteError):
                self.client.batch(CODE)
            self.open.assert_called_once()

    def test_invalid_requests_do_not_connect(self):
        for codes in ("000300", "bad", [], ["%06d.SH" % i for i in range(241)]):
            with self.assertRaises(ValueError):
                self.client.batch(codes)
        with self.assertRaises(ValueError):
            self.client._get("/submit_order")
        self.open.assert_not_called()

    def test_wrong_or_overlapping_codes_rejected(self):
        for data, missing in (({}, []), ({CODE: {}}, [CODE]), ({}, ["000001.SZ"])):
            self.open.side_effect = [health(), response(data=data, missing=missing)]
            with self.assertRaises(q.QuoteError):
                self.client.batch(CODE)

    def test_cli_build_and_complete_capabilities(self):
        info = dict(ready=True, build="new", paths=[*q.PATHS.values(), q.HISTORY])
        for expected, paths, code in (("new", info["paths"], 0), ("old", info["paths"], 2), ("new", [], 2)):
            with mock.patch.object(q.QuoteClient, "health", return_value=dict(info, paths=paths)), \
                    mock.patch.object(q.sys, "argv", ["quotes", "health", "--expect-build", expected]), \
                    mock.patch.object(q.sys, "stdout", io.StringIO()), mock.patch.object(q.sys, "stderr", io.StringIO()):
                self.assertEqual(q.main(), code)

    def test_reject_filled_history(self):
        self.open.side_effect = [health(), response(stock_code=CODE, period="1d", data=[],
                                                    dividend_type="none", subscribe=False, fill_data=True)]
        with self.assertRaises(q.QuoteError):
            self.client.history(CODE)

    def test_backfill_scope_and_permissions(self):
        for code, date in (("600519.SH", "20261219"), ("600519.SH", "20260230"),
                           ("600519.SZ", "20261218"), ("SH", "20261218")):
            with self.assertRaises(ValueError):
                self.client.backfill(code, date)
        with self.assertRaises(ValueError):
            q.QuoteClient("http://127.0.0.1:1691").backfill("600519.SH", "20261218")
        self.open.assert_not_called()

    def test_only_explicit_backfill_can_post_once_and_poll_by_id(self):
        code = "000001.SZ"
        body = dict(stock_code=code, period="1m", date="20261218")
        job = dict(**body, request_id="b"*24)
        self.open.side_effect = [response(**job, state="queued"), response(**job, state="submitted")]
        with mock.patch.object(self.client, "_check") as check, mock.patch.object(
                self.client, "history", side_effect=[dict(data=[dict(time="2026-12-18", close=10)]),
                dict(data=[], minute_quality={}, stock_code=code), dict(data=[], minute_quality={}, stock_code=code)]), \
                mock.patch.object(q.time, "sleep"), mock.patch.object(q.time, "monotonic", side_effect=[0, 0, 2]):
            result = self.client.backfill(code, body["date"], "5m", wait=1)
        check.assert_called_once_with(q.BACKFILL)
        first, second = [call.args[0] for call in self.open.call_args_list]
        self.assertEqual((first.get_method(), second.get_method()), ("POST", "GET"))
        self.assertEqual(first.full_url, q.DEFAULT_URL+q.BACKFILL)
        self.assertEqual(json.loads(first.data), body)
        self.assertIn("request_id="+job["request_id"], second.full_url)
        self.assertFalse(result["verified"])
        self.assertNotIn("data", result)

    def test_no_download_when_day_missing_or_old_model(self):
        with mock.patch.object(self.client, "history", return_value=dict(data=[])):
            with self.assertRaises(q.QuoteError):
                self.client.backfill("600519.SH", "20261218")
        self.open.assert_not_called()
        self.open.return_value = health()
        with mock.patch.object(self.client, "history", side_effect=[
                dict(data=[dict(time="2026-12-18", close=10)]), dict(data=[], minute_quality={}, stock_code="600519.SH")]):
            with self.assertRaises(q.QuoteError):
                self.client.backfill("600519.SH", "20261218", "1m")
        self.assertEqual(self.open.call_args.args[0].get_method(), "GET")
        self.open.assert_called_once()

    def test_sparse_auction_requires_matching_5m_without_inventing_bars(self):
        code = "600519.SH"
        def sample(step):
            bars = [dict(time=f"2026-12-18T{m//60:02}:{m%60:02}:00.000", open=10, high=10, low=10,
                         close=10, volume=step) for start in (570, 780)
                    for m in range(start+step, start+121, step) if m not in (898, 899)]
            return dict(data=bars, minute_quality={}, stock_code=code)
        one, five = sample(1), sample(5)
        five["data"][-1]["volume"] = 3
        daily = dict(data=[dict(time="2026-12-18", close=10)])
        with mock.patch.object(self.client, "history", side_effect=[daily, one, five]):
            out = self.client.backfill(code, "20261218", "1m")
        self.assertEqual(out["state"], "cached")
        self.assertEqual(list(out["data"]), ["1m"])
        self.assertEqual(len(out["data"]["1m"]), 238)
        self.assertFalse(out["after"]["1m"]["full_grid"])
        self.assertEqual(out["after"]["1m"]["missing_auction_times"], ["14:58", "14:59"])
        self.open.assert_not_called()
        five["data"][-1]["volume"] = 4
        self.open.return_value = health()
        with mock.patch.object(self.client, "history", side_effect=[daily, one, five]):
            with self.assertRaises(q.QuoteError):
                self.client.backfill(code, "20261218")
        self.assertEqual(self.open.call_count, 1)
        for idx in (0, 65, -1):
            damaged = sample(1)
            damaged["data"].pop(idx)
            self.assertTrue(q._minute_check(damaged, "2026-12-18", "1m", 10)["issues"])

    def test_0930_trade_requires_5m_confirmation_and_keeps_original_data(self):
        code = "600751.SH"
        def sample(step):
            bars = [dict(time=f"2026-12-18T{m//60:02}:{m%60:02}:00.000", open=10, high=10, low=10,
                         close=10, volume=step) for start in (570, 780)
                    for m in range(start+step, start+121, step)]
            return dict(data=bars, stock_code=code, minute_quality={})
        daily = dict(data=[dict(time="2026-12-18", close=10)])
        one, five = sample(1), sample(5)
        opening = dict(time="2026-12-18T09:30:00.000", open=9, high=9, low=9, close=9, volume=111)
        one["data"].insert(0, opening)
        five["data"][0].update(open=9, low=9, volume=116)
        for period in ("1m", "both"):
            with mock.patch.object(self.client, "history", side_effect=[daily, one, five]):
                out = self.client.backfill(code, "20261218", period)
            self.assertTrue(out["verified"])
            self.assertTrue(out["after"]["1m"]["has_0930_bar"])
            self.assertFalse(out["after"]["1m"]["full_grid"])
            self.assertEqual(len(out["data"]["1m"]), 241)
            self.assertEqual(out["data"]["1m"][0], opening)
        self.open.assert_not_called()
        five["data"][0]["volume"] = 5
        self.open.return_value = health()
        with mock.patch.object(self.client, "history", side_effect=[daily, one, five]):
            with self.assertRaises(q.QuoteError):
                self.client.backfill(code, "20261218", "1m")
        self.assertEqual(self.open.call_args.args[0].get_method(), "GET")
        for broken in ([opening]+one["data"], one["data"][:-1], one["data"][:1]+one["data"][2:],
                       [dict(opening,time="2026-12-18T09:29:00.000")]+one["data"][1:]):
            self.assertTrue(q._minute_check(dict(one,data=broken), "2026-12-18", "1m", 10)["issues"])

    def test_minute_legacy_and_warning_are_not_silent_success(self):
        for extra,reason in [({}, "audit_unavailable"),
                             ({"minute_quality": {CODE: [{"reason": "close_mismatch"}]}}, "close_mismatch")]:
            self.open.side_effect = [health(), response(stock_code=CODE, period="5m", data=[{"close": 7}],
                                                       dividend_type="none", subscribe=False, fill_data=False, **extra)]
            with mock.patch.object(q, "QuoteClient", return_value=self.client), mock.patch.object(
                    q.sys, "argv", ["quotes", "history", CODE, "--period", "5m"]), mock.patch.object(
                    q.sys, "stdout", io.StringIO()) as out:
                self.assertEqual(q.main(), 2)
                self.assertIn(reason, out.getvalue())
