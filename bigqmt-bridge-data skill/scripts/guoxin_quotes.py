# -*- coding: utf-8 -*-
"""国信 iQuant 行情客户端。默认只读，仅 backfill 显式请求单日分钟补线。"""
import argparse
import json
import math
import re
import sys
import time
from datetime import datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


DEFAULT_URL = "http://127.0.0.1:1690"
PATHS = {"tick": "/batch_ticks", "1m": "/batch_minutes", "1d": "/batch_daily"}
HISTORY = "/quotes/history"
BACKFILL = "/quotes/backfill"


class QuoteError(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _code(value):
    code = str(value).strip().upper()
    if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", code):
        raise ValueError("证券代码需带 .SH、.SZ 或 .BJ 后缀")
    return code


def _minute_check(result, date, period, daily_close):
    """按沪深常规结束时标核对，缺少竞价分钟也只报告，不人工补齐。"""
    step = int(period[0])
    expected = [f"{date}T{m//60:02}:{m%60:02}:00.000"
                for start in (570, 780) for m in range(start + step, start + 121, step)]
    rows = result["data"]
    flags = list(result["minute_quality"].get(result["stock_code"], []))
    actual = [r.get("time") for r in rows]
    # 原生补线可能把开盘成交单列在09:30。保留原始记录，须用09:35的价量交叉核验。
    opening = period == "1m" and actual[:1] == [date + "T09:30:00.000"]
    regular = actual[1:] if opening else actual
    # 只允许尾盘两个时标缺省，且必须在下方按真实记录复核5分钟价量。
    absent = [ts for ts in expected[-3:-1] if period == "1m" and ts not in actual]
    if result.get("skipped_invalid_time") or regular != [ts for ts in expected if ts not in absent]:
        flags.append({"reason": "incomplete_timeline"})
    for row in rows:
        values = [row.get(k) for k in ("open", "high", "low", "close", "volume")]
        if (any(type(x) not in (float, int) or not math.isfinite(x) for x in values)
                or min(values[:4]) <= 0 or values[4] < 0
                or not values[2] <= min(values[0], values[3]) <= max(values[0], values[3]) <= values[1]):
            flags.append({"reason": "invalid_bar"})
            break
    else:
        if rows and not math.isclose(rows[-1]["close"], daily_close, abs_tol=1e-6):
            if not any(f.get("reason") == "close_mismatch" for f in flags):
                flags.append({"reason": "close_mismatch"})
    return {"count": len(rows), "last_time": rows[-1].get("time") if rows else None,
            "close": rows[-1].get("close") if rows else None, "issues": flags,
            "missing_auction_times": [ts[11:16] for ts in absent], "has_0930_bar": opening,
            "full_grid": actual == expected}


def _full_depth(tick):
    # 快照存在不代表五档齐全。封板或流动性不足时保留实际档位，不补零。
    for key in ("bidPrice", "askPrice", "bidVol", "askVol"):
        levels = tick.get(key)
        if not isinstance(levels, list) or len(levels) != 5:
            return False
        if not all(type(x) in (float, int) and 0 < x < 1e308 and math.isfinite(x) for x in levels):
            return False
    return True


class QuoteClient:
    def __init__(self, base_url=DEFAULT_URL, timeout=8):
        self.url = base_url.rstrip("/")
        parts = urlsplit(self.url)
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.path or parts.query or parts.fragment or parts.port == 0):
            raise ValueError("行情地址应为不含凭据、路径或参数的 HTTP(S) 地址")
        if not 0 < timeout <= 120:
            raise ValueError("超时应在0到120秒之间")
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())

    def _get(self, path, **params):
        if path not in (*PATHS.values(), HISTORY, "/quote_health"):
            raise ValueError("仅允许纯行情接口")
        target = self.url + path + (("?" + urlencode(params)) if params else "")
        return self._request(Request(target, method="GET"), path)

    def _request(self, request, path):
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            exc.close()
            if path == BACKFILL:
                hint = {400: "核对参数及QMT收市时间", 403: "仅允许本机专用请求", 404: "请求已过期或模型已更换",
                        429: "已有补线请求或正在冷却", 503: "模型或原生下载未就绪"}
                raise QuoteError("补线 HTTP %d，%s" % (exc.code, hint.get(exc.code, "先只读复查，勿重复提交"))) from None
            if exc.code == 404:
                raise QuoteError("当前服务未提供 " + path + "，请核对端口及实际加载的模型版本") from None
            raise QuoteError("行情请求失败，HTTP %d" % exc.code) from None
        except (OSError, HTTPException, ValueError) as exc:
            raise QuoteError("行情连接或响应异常 " + type(exc).__name__) from None
        if (not isinstance(payload, dict) or payload.get("status") != "success"
                or payload.get("source") != "guoxin.iquant"
                or type(payload.get("version")) is not int or payload["version"] != 1):
            raise QuoteError("国信行情接口未成功返回兼容的 v1 响应")
        return payload

    def health(self):
        return self._get("/quote_health")

    def _check(self, path):
        health = self.health()
        if health.get("ready") is not True:
            raise QuoteError("QMT 行情上下文未就绪")
        paths = health.get("paths")
        if not isinstance(paths, list) or path not in paths:
            raise QuoteError("当前模型未声明行情接口 " + path)

    @staticmethod
    def _check_minutes(result, codes):
        # 旧模型仍可供诊断，但不能把没有核验能力的结果当成已通过核验。
        if "minute_quality" not in result:
            result["minute_quality"] = {code: [{"reason": "audit_unavailable"}] for code in codes}
        quality = result["minute_quality"]
        if (not isinstance(quality, dict) or not set(quality).issubset(codes)
                or any(not isinstance(flags, list) or any(not isinstance(x, dict) for x in flags)
                       for flags in quality.values())):
            raise QuoteError("分钟线质量信息与请求不符")

    def batch(self, stock_codes, period="tick", count=5):
        if period not in PATHS or type(count) is not int or not 1 <= count <= 65:
            raise ValueError("周期需为 tick、1m 或 1d，count 为1至65的整数")
        values = stock_codes.split(",") if isinstance(stock_codes, str) else stock_codes
        codes = list(dict.fromkeys(_code(item) for item in values))
        if not 1 <= len(codes) <= (240 if period == "tick" else 40):
            raise ValueError("Tick 支持1至240只，K线支持1至40只")
        path = PATHS[period]
        self._check(path)
        result = self._get(path, stock_codes=",".join(codes), count=count)
        data, missing = result.get("data"), result.get("missing")
        # 请求的每只证券都必须有明确结果，防止串码或漏报缺失。
        if (not isinstance(data, dict) or not isinstance(missing, list)
                or not all(isinstance(code, str) for code in missing)
                or set(data).union(missing) != set(codes) or len(data) + len(missing) != len(codes)):
            raise QuoteError("行情返回的证券与请求不一致")
        for value in data.values():
            rows = [value] if period == "tick" else value
            if (not isinstance(rows, list) or not 1 <= len(rows) <= count
                    or any(not isinstance(row, dict) or not row.get("time") for row in rows)):
                raise QuoteError("行情数据缺少有效记录或时间")
        if period == "tick":
            result["incomplete_depth"] = [code for code, tick in data.items() if not _full_depth(tick)]
        elif period == "1m":
            self._check_minutes(result, codes)
        return result

    def history(self, stock_code, period="1d", count=60, dividend_type="none",
                start_time="", end_time=""):
        code = _code(stock_code)
        if type(count) is not int or not 1 <= count <= 9999:
            raise ValueError("count 为1至9999的整数")
        self._check(HISTORY)
        result = self._get(HISTORY, stock_code=code, period=period, count=count,
                           dividend_type=dividend_type, start_time=start_time, end_time=end_time)
        if (result.get("stock_code") != code or result.get("period") != period
                or result.get("dividend_type") != dividend_type or result.get("fill_data") is not False
                or result.get("subscribe") is not False or not isinstance(result.get("data"), list)
                or any(not isinstance(row, dict) or not isinstance(row.get("time", ""), str)
                       for row in result["data"])):
            raise QuoteError("历史行情的代码、周期、复权、填充、订阅或数据结构不符")
        if period in ("1m", "5m"):
            self._check_minutes(result, [code])
        return result

    def _backfill_job(self, code, date, request_id=None):
        if self.url != DEFAULT_URL:
            raise ValueError("补线仅支持本机1690")
        headers = {"X-QMT-Backfill": "1"}
        if request_id:
            req = Request(self.url + BACKFILL + "?" + urlencode({"request_id": request_id}), headers=headers)
        else:
            body = json.dumps(dict(stock_code=code, date=date, period="1m")).encode()
            req = Request(self.url + BACKFILL, data=body, headers={**headers, "Content-Type": "application/json"})
        job = self._request(req, BACKFILL)
        if (job.get("stock_code") != code or job.get("date") != date or job.get("period") != "1m"
                or not isinstance(job.get("request_id"), str) or not re.fullmatch("[0-9a-f]{24}", job["request_id"])
                or (request_id and job["request_id"] != request_id)
                or job.get("state") not in ("queued", "running", "submitted", "failed", "expired")):
            raise QuoteError("补线响应与请求不符")
        return job

    def backfill(self, stock_code, date, period="both", wait=30):
        """仅显式调用才补线。先查覆盖，按需提交一次，等待期间只发GET。"""
        code = _code(stock_code)
        if self.url != DEFAULT_URL or not re.fullmatch(r"(?:6[0-9]{5}\.SH|[03][0-9]{5}\.SZ)", code):
            raise ValueError("补线仅支持本机1690及沪深股票")
        if period not in ("1m", "5m", "both") or type(wait) is not int or not 1 <= wait <= 120:
            raise ValueError("周期应为1m、5m或both，等待1至120秒")
        if not isinstance(date, str) or not re.fullmatch("20[0-9]{6}", date):
            raise ValueError("日期需为YYYYMMDD")
        day = datetime.strptime(date, "%Y%m%d")
        if day.weekday() >= 5:
            raise ValueError("不能对周末日期发起补线")
        iso = day.date().isoformat()
        daily = self.history(code, "1d", 2, start_time=date+"000000", end_time=date+"235959")
        bars = daily["data"]
        if (len(bars) != 1 or bars[0].get("time", "")[:10] != iso or daily.get("skipped_invalid_time")
                or type(bars[0].get("close")) not in (int, float) or not 0 < bars[0]["close"] < 1e308):
            raise QuoteError("缺少唯一有效的目标交易日日线，未发起下载")
        daily_close = bars[0]["close"]
        periods = ("1m", "5m") if period == "both" else (period,)

        def readback():
            checks, data = {}, {}
            def read_period(p):
                result = self.history(code, p, 300, start_time=date+"090000", end_time=date+"150000")
                checks[p] = _minute_check(result, iso, p, daily_close)
                data[p] = result["data"]

            for p in periods:
                read_period(p)
            if period == "1m" and not checks["1m"]["issues"] and not checks["1m"]["full_grid"]:
                read_period("5m")
            if len(checks) == 2 and not any(v["issues"] for v in checks.values()):
                # 两组时标已按交易时段核验。按窗口结束时间分组，避免开盘多一根造成全天错位。
                start = 0
                for bar in data["5m"]:
                    end = start
                    while end < len(data["1m"]) and data["1m"][end]["time"] <= bar["time"]:
                        end += 1
                    group = data["1m"][start:end]
                    start = end
                    if not group:
                        checks["5m"]["issues"].append({"reason": "empty_window", "time": bar["time"]})
                        continue
                    prices = (group[0]["open"], max(x["high"] for x in group),
                              min(x["low"] for x in group), group[-1]["close"], sum(x["volume"] for x in group))
                    if any(not math.isclose(bar[k], v, abs_tol=1e-6)
                           for k, v in zip(("open", "high", "low", "close", "volume"), prices)):
                        checks["5m"]["issues"].append({"reason": "aggregation_mismatch", "time": bar["time"]})
            return checks, {p: data[p] for p in periods}

        checks, data = readback()
        out = dict(stock_code=code, date=date, period=period, daily_close=daily_close,
                   before=checks, after=checks, state="cached", verified=False)
        if any(v["issues"] for v in checks.values()):
            self._check(BACKFILL)
            job = self._backfill_job(code, date)
            deadline = time.monotonic() + wait
            out["request_id"] = job["request_id"]
            # 无论轮询次数、超时还是回读错误，同一次调用不重复发起原生下载。
            while True:
                out["state"] = job["state"]
                if job["state"] in ("failed", "expired"):
                    out["error"] = job.get("error") or job["state"]
                    return out
                if job["state"] == "submitted":
                    checks, data = readback()
                    out["after"] = checks
                    if not any(v["issues"] for v in checks.values()):
                        break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    out["error"] = "readback_timeout"
                    return out
                time.sleep(min(2, remaining))
                if job["state"] != "submitted":
                    job = self._backfill_job(code, date, job["request_id"])
        out.update(verified=True, data=data)
        return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_URL)
    commands = parser.add_subparsers(dest="command", required=True)
    health = commands.add_parser("health")
    health.add_argument("--expect-build", help="手动加载后核对 1690 正在运行的模型版本")
    batch = commands.add_parser("batch")
    batch.add_argument("stock_codes", nargs="+")
    batch.add_argument("--period", choices=PATHS, default="tick")
    batch.add_argument("--count", type=int, default=5)
    history = commands.add_parser("history")
    history.add_argument("stock_code")
    history.add_argument("--period", default="1d")
    history.add_argument("--count", type=int, default=60)
    history.add_argument("--dividend-type", default="none")
    history.add_argument("--start-time", default="")
    history.add_argument("--end-time", default="")
    backfill = commands.add_parser("backfill", help="按需补单只股票单日1m基础数据，回读指定周期")
    backfill.add_argument("stock_code")
    backfill.add_argument("--date", required=True)
    backfill.add_argument("--period", choices=("1m", "5m", "both"), default="both")
    backfill.add_argument("--wait", type=int, default=30)
    args = vars(parser.parse_args())
    try:
        client = QuoteClient(args.pop("base_url"))
        command = args.pop("command")
        expected = args.pop("expect_build", None)
        result = getattr(client, command)(**args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        if command == "backfill":
            return 0 if result["verified"] else 2
        if command == "health":
            if expected and result.get("build") != expected:
                print("运行中的模型版本与预期不符，请核对 iQuant 实际加载的模型。", file=sys.stderr)
                return 2
            paths = result.get("paths")
            if not isinstance(paths, list) or not all(path in paths for path in (*PATHS.values(), HISTORY)):
                print("当前服务未声明完整的纯行情接口。", file=sys.stderr)
                return 2
            return 0 if result.get("ready") is True else 2
        partial = result.get("missing") or result.get("incomplete_depth") or result.get("skipped_invalid_time")
        return 2 if partial or result.get("minute_quality") or not result["data"] else 0
    except (QuoteError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
