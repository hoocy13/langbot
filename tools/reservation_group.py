"""Send one overdue reservation notification to the verified WeCom test group."""

import asyncio
import hmac
import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from langbot.libs.wecom_ai_bot_api.ws_client import CMD_SEND_MSG, WecomBotWsClient, _generate_req_id
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from openpyxl import Workbook
from sqlalchemy import create_engine, text

from reservation_expiry_preview import BEIJING

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
QUERY = text("""
    SELECT h.`预留单ID` oid,
           COALESCE(NULLIF(TRIM(h.`申请人`), ''), '未填写') applicant,
           h.`预留单号` number, h.`使用结束日期` expiry,
           COALESCE(NULLIF(TRIM(d.`货品编号`), ''), '未填写') code,
           COALESCE(NULLIF(TRIM(d.`货品名称`), ''), '未填写') product,
           SUM(d.`剩余数量`) qty
    FROM `预留单查询` h
    JOIN `预留单货品明细` d ON d.`预留单ID` = h.`预留单ID`
    WHERE h.`状态` = '执行中' AND h.`使用结束日期` <= :now AND d.`剩余数量` > 0
    GROUP BY oid, applicant, number, expiry, code, product
    ORDER BY applicant, expiry DESC, number, code, product
""")
engine = create_engine(
    Path("/run/secrets/reservation_ods_url").read_text(encoding="utf-8").strip(),
    pool_pre_ping=True,
    connect_args={"connect_timeout": 8, "read_timeout": 15},
)


def read_orders(now):
    with engine.connect() as connection:
        connection.exec_driver_sql("START TRANSACTION READ ONLY")
        rows = connection.execute(QUERY, {"now": now.replace(tzinfo=None)}).mappings().all()
    orders = defaultdict(list)
    for row in rows:
        orders[row.oid].append(row)
    return list(orders.values())


def total(order):
    return sum((item.qty for item in order), Decimal(0))


def heading(now):
    return ["【预留单提醒】", f"{now:%H:%M} Beijing ({MONTHS[now.month - 1]} {now.day} · UTC+8)", ""]


def make_text(orders, now):
    groups = defaultdict(list)
    for order in orders:
        header = order[0]
        groups[header.applicant].append(
            f"• {header.number}｜{header.expiry:%m-%d %H:%M} 到期｜剩余 {total(order).normalize():,f}"
        )
    lines = [*heading(now), f"{len(orders)} 张预留单已到期且仍有余量，涉及 {len(groups)} 位申请人。"]
    for applicant, entries in groups.items():
        lines.extend(("", f"{applicant}｜{len(entries)} 单", *entries))
    lines.extend(("", "请确认是否继续留货；无需留货的请及时释放。"))
    return "\n".join(lines)


def make_file_summary(orders, now):
    applicants = len({order[0].applicant for order in orders})
    return "\n".join([
        *heading(now),
        f"{len(orders)} 张预留单已到期且仍有余量，涉及 {applicants} 位申请人。"
        "请查看上方 Excel，确认是否继续留货；无需留货的请及时释放。",
    ])


def workbook_bytes(orders):
    book = Workbook()
    summary = book.active
    summary.title = "预留单"
    details = book.create_sheet("货品明细")
    summary.append(["申请人", "预留单号", "使用结束（北京时间）", "整单剩余", "货品条数"])
    details.append(["申请人", "预留单号", "货品编号", "货品名称", "剩余数量"])
    for order in orders:
        header = order[0]
        summary.append([header.applicant, header.number, header.expiry, total(order), len(order)])
        summary.cell(summary.max_row, 3).number_format = "yyyy-mm-dd hh:mm"
        for item in order:
            details.append([header.applicant, header.number, item.code, item.product, item.qty])
    for sheet, widths in ((summary, (16, 24, 30, 16, 14)), (details, (16, 24, 24, 75, 16))):
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
        for cell, width in zip(sheet[1], widths):
            sheet.column_dimensions[cell.column_letter].width = width
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


class QuietLogger:
    def __init__(self):
        self.ready = asyncio.Event()

    async def info(self, message):
        if message == "Authenticated successfully":
            self.ready.set()

    async def debug(self, *args):
        pass

    warning = error = debug


def test_group_binding():
    binding = json.loads(Path("/app/data/reservation_group_binding.json").read_text(encoding="utf-8"))
    bot_uuid = binding["bot_uuid"]
    workflow_uuid = binding["workflow_uuid"]
    with sqlite3.connect("file:/app/data/langbot.db?mode=ro", uri=True) as db:
        config = json.loads(db.execute(
            "SELECT adapter_config FROM bots WHERE uuid=? AND enable=1", (bot_uuid,)
        ).fetchone()[0])
        graph = json.loads(db.execute(
            "SELECT graph FROM workflows WHERE uuid=?", (workflow_uuid,)
        ).fetchone()[0])
    start = next(node["config"] for node in graph["nodes"] if node["type"] == "start")
    send = next(node["config"] for node in graph["nodes"] if node["type"] == "send")
    if start.get("bot_uuid") != bot_uuid or send.get("target_type") != "group" or not send.get("target_id"):
        raise RuntimeError("Test group binding is invalid")
    return config, send["target_id"]


async def deliver(message, workbook, filename):
    config, group = test_group_binding()
    logger = QuietLogger()
    client = WecomBotWsClient(
        bot_id=config["BotId"], secret=config["Secret"], logger=logger, max_reconnect_attempts=0,
    )
    connection = asyncio.create_task(client.connect())
    try:
        await asyncio.wait_for(logger.ready.wait(), 12)
        if workbook is None:
            ack = await client.send_message(group, message)
        else:
            media = await client.upload_media(workbook, filename, "file")
            if not media:
                raise RuntimeError("WeCom upload failed")
            ack = await client._send_reply(
                _generate_req_id(CMD_SEND_MSG),
                {"chatid": group, "chat_type": 2, "msgtype": "file", "file": {"media_id": media["media_id"]}},
                cmd=CMD_SEND_MSG,
            )
        if not ack or ack.get("errcode") != 0:
            raise RuntimeError("WeCom did not acknowledge delivery")
        if workbook is not None:
            summary_ack = await client.send_message(group, message)
            if not summary_ack or summary_ack.get("errcode") != 0:
                raise RuntimeError("Excel sent; WeCom did not acknowledge the text summary")
    finally:
        await client.disconnect()
        await asyncio.gather(connection, return_exceptions=True)


delivery_lock = asyncio.Lock()
mcp = FastMCP(
    "Reservation group delivery", host="0.0.0.0", port=8000, stateless_http=True,
    transport_security=TransportSecuritySettings(allowed_hosts=["reservation-group:8000"]),
)


def authorize_workflow(authorization):
    expected = Path("/run/secrets/reservation_group_key").read_text().strip()
    if not expected or not hmac.compare_digest(authorization, expected):
        raise PermissionError("Workflow authorization required")


@mcp.tool()
async def send_overdue_reservations_to_test_group(authorization: str) -> dict:
    """Run the authorized scheduled BI reminder for the fixed test group."""
    authorize_workflow(authorization)
    if delivery_lock.locked():
        raise RuntimeError("A delivery is already running")
    async with delivery_lock:
        now = datetime.now(BEIJING)
        try:
            orders = await asyncio.to_thread(read_orders, now)
            if not orders:
                return {"status": "skipped", "orders": 0}
            message = make_text(orders, now)
            use_file = len(orders) > 15 or len(message.encode("utf-8")) > 1800
            workbook = await asyncio.to_thread(workbook_bytes, orders) if use_file else None
            if use_file:
                message = make_file_summary(orders, now)
            await deliver(message, workbook, f"已到期预留单_{now:%Y-%m-%d}_{len(orders)}单.xlsx")
        except Exception as exc:
            print(f"Reservation group delivery failed: {type(exc).__name__}", flush=True)
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError("Reservation query or delivery failed") from None
        return {"status": "sent", "orders": len(orders), "format": "excel" if use_file else "text"}


@mcp.tool()
async def send_reservation_term_violations_to_test_group(authorization: str) -> dict:
    """Send the current reservation term violations to the fixed test group."""
    authorize_workflow(authorization)
    if delivery_lock.locked():
        raise RuntimeError("A delivery is already running")
    from reservation_term_delivery import run

    async with delivery_lock:
        return await run(preview=False)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
