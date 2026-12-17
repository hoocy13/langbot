"""Run inside the local BI backend to preview orders expiring today or tomorrow."""

import argparse
from datetime import date, datetime, timedelta, timezone
from io import StringIO

from sqlalchemy import text

BEIJING = timezone(timedelta(hours=8))
BI_PATH = "/inventory/reservations"

EXPIRING_ORDERS = text("""
    SELECT h.`预留单号` AS number, h.`使用结束日期` AS expires_at,
           h.`预留仓库` AS warehouse, h.`预留对象` AS reserved_for,
           h.`状态` AS status, h.`到期释放` AS release_rule,
           SUM(d.`剩余数量`) AS remaining
    FROM `预留单查询` h
    JOIN `预留单货品明细` d ON d.`预留单ID` = h.`预留单ID`
    WHERE h.`使用结束日期` >= :start AND h.`使用结束日期` < :end
      AND d.`剩余数量` > 0
    GROUP BY h.`预留单ID`, h.`预留单号`, h.`使用结束日期`, h.`预留仓库`,
             h.`预留对象`, h.`状态`, h.`到期释放`
    ORDER BY expires_at, number
""")

SOURCE_COVERAGE = text("""
    SELECT (SELECT MAX(`updatetime`) FROM `预留单查询`) AS headers_updated_at,
           (SELECT MAX(`updatetime`) FROM `预留单货品明细`) AS details_updated_at
""")


def build_reminder(engine, today, heading):
    tomorrow = today + timedelta(days=1)
    with engine.connect() as connection:
        connection.exec_driver_sql("START TRANSACTION READ ONLY")
        coverage = connection.execute(SOURCE_COVERAGE).mappings().one()
        orders = connection.execute(
            EXPIRING_ORDERS, {"start": today, "end": tomorrow + timedelta(days=1)}
        ).mappings().all()

    output = StringIO()
    print(heading, file=output)
    headers_updated = coverage.headers_updated_at
    details_updated = coverage.details_updated_at
    if headers_updated and headers_updated == details_updated:
        print(f"BI 最新记录：{headers_updated}（北京时间）", file=output)
    else:
        print(
            f"BI 最新记录：单头 {headers_updated or '未知'}｜明细 {details_updated or '未知'}",
            file=output,
        )
    print(f"合计 {len(orders)} 单", file=output)
    for label, day in (("今天", today), ("明天", tomorrow)):
        due = [order for order in orders if str(order.expires_at)[:10] == day.isoformat()]
        print(f"\n{label}到期（{day}）｜{len(due)} 单", file=output)
        for order in due:
            quantity = format(order.remaining, ",f")
            if "." in quantity:
                quantity = quantity.rstrip("0").rstrip(".")
            expiry = order.expires_at.strftime("%H:%M:%S")
            release = order.release_rule if order.release_rule is not None else "未设置释放方式"
            print(
                f"\n• {order.number}｜{expiry} 到期｜剩余 {quantity}\n"
                f"  {order.warehouse or '仓库未填'}｜{order.status or '状态未填'}｜{release}\n"
                f"  预留对象：{order.reserved_for or '未填'}",
                file=output,
            )
    print(f"\nBI 预留单分析：{BI_PATH}", file=output)
    return output.getvalue().rstrip()


def main():
    from app.db.ods import ods_engine

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(BEIJING).date())
    today = parser.parse_args().date
    if ods_engine is None:
        raise SystemExit("BI ODS 未配置，无法生成预览。")
    print(build_reminder(ods_engine, today, "预留单到期提醒（本地预览）"))


if __name__ == "__main__":
    main()
