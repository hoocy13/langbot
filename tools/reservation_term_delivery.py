"""Preview or send reservations that currently exceed their allowed term."""

import argparse
import asyncio
import base64
import json
from datetime import datetime
from io import BytesIO

from openpyxl import Workbook

from reservation_group import engine, heading, deliver
from reservation_term_preview import BEIJING, QUERY, load_rules, violations


def read_violations(now):
    rules = load_rules()
    with engine.connect() as connection:
        connection.exec_driver_sql("START TRANSACTION READ ONLY")
        rows = connection.execute(QUERY, {"now": now.replace(tzinfo=None)}).mappings().all()
    results = []
    for row in rows:
        days, matches = violations(row, rules)
        if not matches:
            continue
        results.append((row, days, matches))
    return results


def make_workbook(results):
    book = Workbook()
    sheet = book.active
    sheet.title = "期限超标"
    sheet.append(["申请人", "预留单号", "使用开始", "使用结束", "计划天数", "预留对象及超限情况"])
    for row, days, matches in results:
        reasons = "；".join(f"{name}｜上限 {limit} 天｜超出 {days - limit:.2f} 天" for name, limit in matches)
        sheet.append([row.applicant or "未填写", row.number, row.starts_at, row.ends_at, round(days, 2), reasons])
        for cell in sheet[sheet.max_row]:
            if cell.data_type == "f":
                cell.data_type = "s"
        for column in (3, 4):
            sheet.cell(sheet.max_row, column).number_format = "yyyy-mm-dd hh:mm"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for cell, width in zip(sheet[1], (16, 22, 23, 23, 13, 70)):
        sheet.column_dimensions[cell.column_letter].width = width
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def make_message(results, now):
    lines = heading(now)
    lines[0] = "【预留期限超标提醒】"
    lines.append(f"当前有 {len(results)} 张预留单超过使用期限上限。")
    for row, days, matches in results:
        reasons = "；".join(f"{obj}超出 {days - limit:.2f} 天" for obj, limit in matches)
        lines.append(f"• {row.applicant or '未填写'}｜{row.number}｜{reasons}")
    return "\n".join(lines)


async def run(preview):
    now = datetime.now(BEIJING)
    results = await asyncio.to_thread(read_violations, now)
    if preview:
        print(base64.b64encode(make_workbook(results)).decode("ascii"))
        return
    if not results:
        return {"status": "skipped", "orders": 0}
    message = make_message(results, now)
    use_file = len(results) > 15 or len(message.encode("utf-8")) > 1800
    workbook = await asyncio.to_thread(make_workbook, results) if use_file else None
    if workbook is not None:
        lines = heading(now)
        lines[0] = "【预留期限超标提醒】"
        applicants = len({row.applicant or "未填写" for row, *_ in results})
        lines.extend([
            f"当前有 {len(results)} 张预留单超过使用期限上限，涉及 {applicants} 位申请人。",
            "请查看上方 Excel，核对使用结束日期；确需长期留货的，请补充预计使用时间。",
        ])
        message = "\n".join(lines)
    await deliver(message, workbook, f"预留期限超标_{now:%Y-%m-%d}_{len(results)}单.xlsx")
    return {
        "status": "sent", "orders": len(results),
        "format": "excel_and_summary" if use_file else "text",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="Write the Excel as base64 without sending.")
    args = parser.parse_args()
    result = asyncio.run(run(args.preview))
    if result is not None:
        print(json.dumps(result))
