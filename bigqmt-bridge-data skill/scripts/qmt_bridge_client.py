# -*- coding: utf-8 -*-
"""大QMT HTTP 桥接只读客户端。

既可作为命令行工具输出 JSON/CSV，也可作为模块导入量化分析脚本。
本文件只调用健康与行情读取接口，不包含下单、撤单或数据库写入能力。
"""

import argparse
import csv
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, HTTPRedirectHandler, build_opener


DEFAULT_BASE_URL = "http://127.0.0.1:1693"
DEFAULT_TIMEOUT = 75.0  # 大于服务端默认60秒RPC超时；不能替代定时器诊断。
DEFAULT_FIELDS = ["open", "high", "low", "close", "volume"]
READ_PATHS = frozenset(("/health", "/tick", "/market", "/history_data"))


class BridgeError(RuntimeError):
    """桥接连接失败、HTTP 错误或服务端业务错误。"""


def _utc_now():
    """记录外部客户端收到数据的 UTC 时间，不冒充交易所行情时间。"""
    return datetime.now(timezone.utc).isoformat()


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # 禁止重定向，避免把令牌带到其他目标。


def _code(value):
    code = str(value).strip().upper()
    if not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code):
        raise ValueError("证券代码须为六位数字及.SH/.SZ/.BJ后缀")
    return code


def history_quality(rows, expected_latest_date=None):
    """记录真实缓存覆盖；不把周末抓取时间当行情时间，不自动补行。"""
    if expected_latest_date is not None:
        if not isinstance(expected_latest_date, str) or not re.fullmatch(r"\d{8}", expected_latest_date):
            raise ValueError("expected_latest_date须为YYYYMMDD")
        datetime.strptime(expected_latest_date, "%Y%m%d")
    times, warnings = [], []
    for row in rows:
        stamp = row.get("time")
        if isinstance(stamp, str) and re.fullmatch(r"\d{8}(\d{6})?", stamp):
            try:
                datetime.strptime(stamp, "%Y%m%d" if len(stamp) == 8 else "%Y%m%d%H%M%S")
                times.append(stamp)
            except ValueError:
                pass
    if not rows:
        warnings.append("empty_history: 原生缓存未返回数据")
    elif len(times) != len(rows):
        warnings.append("unknown_time: 部分行情时间无法确认")
    if expected_latest_date and times and max(times)[:8] < expected_latest_date:
        warnings.append("stale_history: 最新数据早于指定目标日期")
    return {"row_count": len(rows), "first_time": min(times) if times else None,
            "last_time": max(times) if times else None, "expected_latest_date": expected_latest_date,
            "warnings": warnings, "continuity_verified": False,
            "freshness_note": "仅核对指定日期下界，不证明最新行情或交易日历连续性"}


def _parse_fields(value):
    """把逗号分隔字段转换为去重列表，并保留原始顺序。"""
    if isinstance(value, (list, tuple)):
        candidates = value
    else:
        candidates = str(value or "").split(",")
    fields = []
    seen = set()
    for item in candidates:
        field = str(item or "").strip()
        if field and field not in seen:
            fields.append(field)
            seen.add(field)
    # 通用服务端从DataFrame索引补time，不要求原生接口提供time列。
    return [f for f in (fields or list(DEFAULT_FIELDS)) if f != "time"]


class BridgeClient:
    """大QMT行情桥接客户端。模块方法返回服务端原始业务 payload。"""

    def __init__(self, base_url=None, timeout=DEFAULT_TIMEOUT, token=None):
        self.base_url = str(base_url or os.getenv("BIG_QMT_BRIDGE_BASE_URL", DEFAULT_BASE_URL)).strip().rstrip("/")
        self.timeout = float(timeout)
        parsed = urlparse(self.base_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment or parsed.path):
            raise ValueError("桥接地址须为无凭据、路径、查询参数及片段的HTTP地址")
        try:
            parsed.port
        except ValueError:
            raise ValueError("桥接端口无效") from None
        if not math.isfinite(self.timeout) or self.timeout <= 60:
            raise ValueError("timeout须为大于60的有限秒数，默认75")
        self.token = os.getenv("BIG_QMT_BRIDGE_TOKEN", "") if token is None else token
        if not isinstance(self.token, str) or "\r" in self.token or "\n" in self.token:
            raise ValueError("token须为不含换行的字符串")
        self._opener = build_opener(_NoRedirect())
        self.last_health = None

    def _request(self, path, params=None):
        """发送 GET 请求并将网络错误统一转换为可操作的 BridgeError。"""
        if path not in READ_PATHS:
            raise ValueError("此客户端只允许健康和行情GET接口")
        if path != "/health":
            self.require_ready()  # 模块与CLI同样受保护，不依赖调用者主动健康检查。
        query = urlencode({k: str(v).lower() if isinstance(v, bool) else v
                           for k, v in (params or {}).items() if v is not None})
        url = self.base_url + path + (("?" + query) if query else "")
        request = Request(url, method="GET")
        request.add_header("Accept", "application/json")
        if self.token:
            request.add_header("X-QMT-Bridge-Token", self.token)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                raw_body = response.read().decode("utf-8")
        except HTTPError as exc:
            message = ""
            try:
                error = json.loads(exc.read(65536).decode("utf-8"))
                if path != "/health" and isinstance(error, dict):
                    message = str(error.get("message", ""))
                    if self.token:
                        message = message.replace(self.token, "[redacted]")
                    message = message[:1000]
            except (ValueError, OSError, HTTPException):
                pass
            finally:
                exc.close()
            raise BridgeError("HTTP {}: {}".format(exc.code, message)) from None
        except (OSError, URLError, HTTPException):
            raise BridgeError("连接失败、超时或响应中断；检查监听及原生定时器，不自动重试") from None
        except UnicodeError:
            raise BridgeError("桥接响应不是UTF-8") from None

        try:
            payload = json.loads(raw_body)  # 保留none、中文和空格，不猜测性修复文本。
        except ValueError:
            raise BridgeError("桥接服务未返回有效JSON") from None
        if not isinstance(payload, dict):
            raise BridgeError("桥接响应必须是 JSON 对象")
        if payload.get("status") != "success":
            raise BridgeError("桥接响应状态无效，请检查服务端日志")
        return payload

    def health(self):
        result = self._request("/health")
        if (result.get("product") != "qmt_bridge_standard" or type(result.get("api_version")) is not int
                or result["api_version"] != 1):
            raise BridgeError("产品/API不匹配：仅支持qmt_bridge_standard API v1，不自动兼容旧版1690")
        self.last_health = result
        return result

    def require_ready(self):
        """服务存在但大QMT上下文未就绪时也应停止，避免把未就绪当空行情。"""
        payload = self.health()
        caps = payload.get("capabilities")
        available = (isinstance(caps, list) and "market_data" in caps) or (isinstance(caps, dict) and caps.get("market_data") is True)
        if not available:
            raise BridgeError("服务缺少market_data能力")
        if payload.get("runtime_ready") is not True:
            raise BridgeError("大QMT上下文尚未初始化")
        if payload.get("rpc_ready") is not True:
            raise BridgeError("RPC心跳未就绪或缺失：检查timer_count/last_timer_at，旧版需更新后重载")
        return payload

    def get_tick(self, stock_code):
        return self._get_snapshot("/tick", stock_code)

    def get_market(self, stock_code):
        return self._get_snapshot("/market", stock_code)

    def _get_snapshot(self, path, stock_code):
        code = _code(stock_code)
        result = self._request(path, {"stock_code": code})
        if result.get("stock_code") != code or not isinstance(result.get("data"), dict) or not result["data"]:
            raise BridgeError("Tick代码不一致或无有效快照")
        return result

    def get_history(
        self,
        stock_code,
        period="1d",
        count=60,
        fields=None,
        start_time="",
        end_time="",
        dividend_type="none",
        fill_data=False,
        subscribe=False,
        expected_latest_date=None,
    ):
        stock_code = _code(stock_code)
        if type(count) is not int or not 1 <= count <= 10000:
            raise ValueError("count须为1至10000的整数")
        if type(fill_data) is not bool or subscribe is not False:
            raise ValueError("fill_data须为布尔值；只读缓存要求subscribe=False")
        history_quality([], expected_latest_date)  # 在访问网络前验证可选目标日期。
        field_list = _parse_fields(fields)
        result = self._request(
            "/history_data",
            {
                "stock_code": stock_code,
                "period": period,
                "count": int(count),
                "fields": ",".join(field_list),
                "start_time": start_time,
                "end_time": end_time,
                "dividend_type": dividend_type,
                "fill_data": fill_data,
                "subscribe": False,
            },
        )
        rows = result.get("data")
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise BridgeError("历史data须为行对象列表")
        expected = dict(stock_code=stock_code, period=period, fields=field_list,
                        dividend_type=dividend_type, fill_data=fill_data, subscribe=False)
        if any(k not in result or result[k] != v for k, v in expected.items()):
            raise BridgeError("历史元数据与请求不一致，无法确认周期/复权/填充合同")
        result["quality"] = history_quality(rows, expected_latest_date)
        return result

    def get_many_history(
        self,
        stock_codes,
        period="1d",
        count=60,
        fields=None,
        start_time="",
        end_time="",
        dividend_type="none",
        fill_data=False,
        subscribe=False,
        expected_latest_date=None,
    ):
        """逐标的查询并拼成长表；单个失败不会抹掉其他成功数据。"""
        rows = []
        errors = []
        for raw_code in stock_codes:
            code = str(raw_code or "").strip()
            try:
                payload = self.get_history(
                    code,
                    period=period,
                    count=count,
                    fields=fields,
                    start_time=start_time,
                    end_time=end_time,
                    dividend_type=dividend_type,
                    fill_data=fill_data,
                    subscribe=subscribe,
                    expected_latest_date=expected_latest_date,
                )
                if payload["quality"]["warnings"]:
                    errors.append({"stock_code": code, "message": "; ".join(payload["quality"]["warnings"]),
                                   "quality": payload["quality"]})
                normalized_code = payload.get("stock_code") or code
                stock_name = payload.get("stock_name") or ""
                normalized_period = payload.get("period") or period
                for source_row in payload.get("data") or []:
                    row = dict(source_row)
                    row.update({
                        "stock_code": normalized_code,
                        "stock_name": stock_name,
                        "period": normalized_period,
                    })
                    rows.append(row)
            except (BridgeError, ValueError) as exc:
                errors.append({"stock_code": code, "message": str(exc)})
        return rows, errors


def _build_envelope(client, command, request_params, payload):
    """统一添加调用元数据，便于后续审计数据来源与抓取时间。"""
    return {
        "meta": {
            "source": "bigqmt_http_bridge",
            "base_url": client.base_url,
            "endpoint": command,
            "fetched_at": _utc_now(),
            "request": request_params,
            "product": (client.last_health or {}).get("product"),
            "api_version": (client.last_health or {}).get("api_version"),
            "source_version": (client.last_health or {}).get("source_version"),
            "stream_id": (client.last_health or {}).get("stream_id"),
            "fetched_at_note": "UTC客户端抓取时间，不等同于交易所行情时间",
        },
        "payload": payload,
    }


def _csv_safe(value):
    """嵌套数组或对象以 JSON 字符串写入 CSV，避免丢字段。"""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def _write_csv(rows, stream):
    """按首次出现顺序汇总列，兼容不同标的偶尔返回不同字段。"""
    rows = list(rows or [])
    if not rows:
        return
    fieldnames = []
    seen = set()
    for row in rows:
        for key in row.keys():
            if key not in seen:
                seen.add(key)
                fieldnames.append(key)
    writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _csv_safe(value) for key, value in row.items()})


def _open_output(path, newline=None):
    """输出文件统一用 UTF-8 BOM，方便 Windows Excel 直接识别中文。"""
    if not path:
        return None
    return open(path, "w", encoding="utf-8-sig", newline=newline)


def _emit_result(envelope, output_format, output_path, compact=False):
    # 先校验格式，避免把Tick字典当CSV行或错误请求截断已有输出文件。
    payload = envelope["payload"]
    rows = payload.get("rows", payload.get("data"))
    if output_format == "csv" and (envelope["meta"]["endpoint"] not in ("history", "batch-history")
            or not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)):
        raise BridgeError("CSV只支持history/batch-history，其他命令请用JSON")
    target = _open_output(output_path, newline="" if output_format == "csv" else None)
    stream = target or sys.stdout
    try:
        if output_format == "csv":
            payload = envelope["payload"]
            if isinstance(payload, dict) and "rows" in payload:
                rows = payload["rows"]
            elif isinstance(payload, dict) and "data" in payload:
                rows = payload["data"]
            else:
                raise BridgeError("该命令不适合 CSV；tick/market 请使用 JSON")
            _write_csv(rows, stream)
        else:
            indent = None if compact else 2
            json.dump(envelope, stream, ensure_ascii=False, indent=indent)
            stream.write("\n")
    finally:
        if target is not None:
            target.close()
    if output_format == "csv" and output_path:
        # CSV 本身不适合混入注释行，因此用同名 sidecar 保存来源、抓取时间、
        # 行数和部分失败信息，保证后续量化拼接仍可追溯。
        payload = envelope["payload"]
        rows = payload.get("rows", payload.get("data", [])) if isinstance(payload, dict) else []
        sidecar = {
            "meta": envelope["meta"],
            "summary": {
                "status": payload.get("status", "success") if isinstance(payload, dict) else "success",
                "row_count": len(rows or []),
                "errors": payload.get("errors", []) if isinstance(payload, dict) else [],
                "quality": payload.get("quality"),
                "coverage": history_quality(rows),
            },
        }
        with open(output_path + ".meta.json", "w", encoding="utf-8") as meta_file:
            json.dump(sidecar, meta_file, ensure_ascii=False, indent=2)
            meta_file.write("\n")


def build_parser():
    parser = argparse.ArgumentParser(description="大QMT HTTP桥接只读行情客户端")
    parser.add_argument("--base-url", default=None, help="默认BIG_QMT_BRIDGE_BASE_URL或本机1693")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="大于服务端默认60秒，默认75")
    parser.add_argument("--output", help="输出文件；不指定则写到标准输出")
    parser.add_argument("--format", choices=("json", "csv"), default="json", help="输出格式")
    parser.add_argument("--compact", action="store_true", help="JSON输出不缩进")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common_arguments_after_command(target):
        """允许常用全局参数放在子命令后，符合日常命令行书写习惯。

        使用 SUPPRESS 避免子解析器的默认值覆盖放在子命令前的同名参数。
        """
        target.add_argument("--base-url", default=argparse.SUPPRESS)
        target.add_argument("--timeout", type=float, default=argparse.SUPPRESS)
        target.add_argument("--output", default=argparse.SUPPRESS)
        target.add_argument("--format", choices=("json", "csv"), default=argparse.SUPPRESS)
        target.add_argument("--compact", action="store_true", default=argparse.SUPPRESS)

    health_parser = subparsers.add_parser("health", help="检查服务和大QMT运行时")
    add_common_arguments_after_command(health_parser)
    tick_parser = subparsers.add_parser("tick", help="获取最新tick五档行情")
    tick_parser.add_argument("stock_code")
    add_common_arguments_after_command(tick_parser)

    market_parser = subparsers.add_parser("market", help="通用版Tick快照别名，没有chart")
    market_parser.add_argument("stock_code")
    add_common_arguments_after_command(market_parser)

    def add_history_arguments(target):
        target.add_argument("--period", default="1d")
        target.add_argument("--count", type=int, default=60)
        target.add_argument("--fields", default=",".join(DEFAULT_FIELDS))
        target.add_argument("--start-time", default="")
        target.add_argument("--end-time", default="")
        target.add_argument("--dividend-type", default="none")
        target.add_argument("--fill-data", choices=("true", "false"), default="false")
        target.add_argument("--expected-latest-date", help="可选最新数据日期下界YYYYMMDD，不自动推断交易日")

    history_parser = subparsers.add_parser("history", help="获取单标的历史行情")
    history_parser.add_argument("stock_code")
    add_history_arguments(history_parser)
    add_common_arguments_after_command(history_parser)

    batch_parser = subparsers.add_parser("batch-history", help="获取多标的历史行情长表")
    batch_parser.add_argument("stock_codes", nargs="+")
    add_history_arguments(batch_parser)
    add_common_arguments_after_command(batch_parser)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    client = None
    try:
        client = BridgeClient(args.base_url, args.timeout)
        if args.command == "health":
            payload = client.health()
            request_params = {}
        elif args.command == "tick":
            request_params = {"stock_code": args.stock_code}
            payload = client.get_tick(args.stock_code)
        elif args.command == "market":
            request_params = {"stock_code": args.stock_code}
            payload = client.get_market(args.stock_code)
        elif args.command == "history":
            request_params = {
                "stock_code": args.stock_code,
                "period": args.period,
                "count": args.count,
                "fields": _parse_fields(args.fields),
                "start_time": args.start_time,
                "end_time": args.end_time,
                "dividend_type": args.dividend_type,
                "fill_data": args.fill_data == "true", "subscribe": False,
                "expected_latest_date": args.expected_latest_date,
            }
            payload = client.get_history(
                args.stock_code,
                args.period,
                args.count,
                args.fields,
                args.start_time,
                args.end_time,
                args.dividend_type,
                fill_data=args.fill_data == "true", expected_latest_date=args.expected_latest_date,
            )
        else:
            request_params = {
                "stock_codes": args.stock_codes,
                "period": args.period,
                "count": args.count,
                "fields": _parse_fields(args.fields),
                "start_time": args.start_time,
                "end_time": args.end_time,
                "dividend_type": args.dividend_type,
                "fill_data": args.fill_data == "true", "subscribe": False,
                "expected_latest_date": args.expected_latest_date,
            }
            rows, errors = client.get_many_history(
                args.stock_codes,
                args.period,
                args.count,
                args.fields,
                args.start_time,
                args.end_time,
                args.dividend_type,
                fill_data=args.fill_data == "true", expected_latest_date=args.expected_latest_date,
            )
            payload = {
                "status": "success" if not errors else ("partial" if rows else "error"),
                "rows": rows,
                "row_count": len(rows),
                "errors": errors,
            }
        envelope = _build_envelope(client, args.command, request_params, payload)
        _emit_result(envelope, args.format, args.output, args.compact)
        if args.command == "health":
            caps = payload.get("capabilities")
            available = (isinstance(caps, list) and "market_data" in caps) or (isinstance(caps, dict) and caps.get("market_data") is True)
            return 0 if payload.get("runtime_ready") is True and payload.get("rpc_ready") is True and available else 1
        if payload.get("status") == "error":
            return 1
        return 2 if payload.get("status") == "partial" or payload.get("quality", {}).get("warnings") else 0
    except (BridgeError, ValueError, OSError) as exc:
        error = {
            "meta": {
                "source": "bigqmt_http_bridge",
                "base_url": getattr(client, "base_url", None),
                "endpoint": args.command,
                "fetched_at": _utc_now(),
            },
            "payload": {"status": "error", "message": "输出文件无法写入" if isinstance(exc, OSError) else str(exc)},
        }
        json.dump(error, sys.stderr, ensure_ascii=False, indent=2)
        sys.stderr.write("\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
