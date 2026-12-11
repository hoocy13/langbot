"""Generate a fresh personal brief inside the local LangBot container."""

import asyncio
import html
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

BEIJING = timezone(timedelta(hours=8))
EASTERN = ZoneInfo("America/New_York")
HOT_LIST = "https://www.974.cn/tool/hot/weibo/"
WECHAT_API = "https://ilinkai.weixin.qq.com"


def read_url(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
    with urlopen(request, timeout=8) as response:
        return response.read().decode("utf-8")


def quote(ticker):
    params = urlencode({"symbol": ticker, "fields": "close,change,update_mode"})
    try:
        result = json.loads(read_url(f"https://scanner.tradingview.com/symbol?{params}"))
        return float(result["close"]), float(result["change"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def market_line(name, result, digits):
    if result is None:
        return f"{name} 暂未取到报价"
    price, change = result
    arrow = "▲" if change > 0 else "▼" if change < 0 else "—"
    return f"{name} {price:,.{digits}f} {arrow} {change:+.2f}%"


def clock_line(local_time, city):
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    offset_hours = int(local_time.utcoffset().total_seconds() / 3600)
    return f"{local_time:%H:%M} {city} ({months[local_time.month - 1]} {local_time.day} · UTC{offset_hours:+d})"


def trending():
    try:
        page = read_url(HOT_LIST)
        stamp = re.search(r"更新于 (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) · 数据来自", page)
        if stamp is None:
            raise ValueError("missing update time")
        updated = datetime.fromisoformat(stamp[1]).replace(tzinfo=BEIJING)
        age = datetime.now(BEIJING) - updated
        rows = re.findall(r'class="rk">(\d+)</span><span class="tt"><a[^>]*>([^<]+)</a>', page)[:10]
        if not -timedelta(minutes=1) <= age <= timedelta(minutes=20):
            raise ValueError("stale ranking")
        if [int(rank) for rank, _ in rows] != list(range(1, 11)):
            raise ValueError("incomplete ranking")
        topics = [f"{rank}. {html.unescape(title).strip()}" for rank, title in rows]
        return topics
    except (OSError, ValueError):
        return ["暂未取到最新榜单"]


async def send(message):
    from langbot.libs.openclaw_weixin_api.client import ApiError, OpenClawWeixinClient, _chunk_text

    with sqlite3.connect("file:/app/data/langbot.db?mode=ro", uri=True) as database:
        rows = database.execute(
            "SELECT adapter_config, event_bindings FROM bots WHERE adapter = ? AND enable = 1",
            ("openclaw-weixin",),
        ).fetchmany(2)
    if len(rows) != 1:
        raise SystemExit("无法确认唯一已启用的个人微信机器人。")
    configuration, bindings = rows[0]
    configuration = json.loads(configuration)
    peers = set(re.findall(r"[a-zA-Z0-9_-]+@im\.wechat", bindings))
    if len(peers) != 1 or configuration.get("base_url") != WECHAT_API:
        raise SystemExit("无法确认已启用的唯一私聊目标。")
    if not configuration.get("token") or len(_chunk_text(message)) != 1:
        raise SystemExit("微信凭据不可用或简报无法作为单条发送。")
    client = OpenClawWeixinClient(base_url=WECHAT_API, token=configuration["token"])
    try:
        await client.send_text(peers.pop(), message, context_token="")
    except ApiError as error:
        raise SystemExit(f"微信接口发送失败（HTTP {error.status}，微信错误码 {error.code}）。") from None
    except Exception as error:
        raise SystemExit(f"微信接口发送失败（{type(error).__name__}）。") from None
    finally:
        await client.close()
    print("微信接口已接受一条个人简报。发送内容如下。")
    print(message)


def build_message():
    gold = quote("TVC:GOLD")
    bitcoin = quote("BINANCE:BTCUSDT")
    exchange = quote("FX_IDC:USDCNY")
    now = datetime.now(BEIJING)
    eastern = now.astimezone(EASTERN)
    converted = (
        f"¥{gold[0] * exchange[0] / 31.1034768:,.2f}/克"
        if gold and exchange else "暂无法换算"
    )
    return "\n".join([
        f"【个人简报｜{now.month} 月 {now.day} 日】",
        clock_line(now, "Beijing"),
        clock_line(eastern, "New York"),
        "",
        "行情｜",
        market_line("GOLD", gold, 3),
        f"GOLD 人民币 {converted}",
        market_line("BTCUSDT", bitcoin, 2),
        "",
        "微博热搜｜",
        *trending(),
    ])


def main():
    if sys.argv[1:] not in ([], ["--send"]):
        raise SystemExit("只支持预览或 --send。")
    message = build_message()
    if sys.argv[1:] == ["--send"]:
        asyncio.run(send(message))
    else:
        print(message)


if __name__ == "__main__":
    main()
