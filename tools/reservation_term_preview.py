"""Preview active reservations whose planned term exceeds the configured limit."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text

from reservation_expiry_preview import BEIJING

QUERY = text("""
    SELECT h.`预留单号` AS number, h.`申请人` AS applicant,
           h.`预留对象` AS reserved_for,
           h.`使用起始日期` AS starts_at, h.`使用结束日期` AS ends_at
    FROM `预留单查询` h
    WHERE h.`状态` = '执行中' AND h.`使用结束日期` > :now
      AND h.`使用起始日期` IS NOT NULL
      AND EXISTS (
          SELECT 1 FROM `预留单货品明细` d
          WHERE d.`预留单ID` = h.`预留单ID` AND d.`剩余数量` > 0
      )
    ORDER BY h.`申请人`, h.`预留单号`
""")


def violations(row, rules):
    duration = row.ends_at - row.starts_at
    objects = dict.fromkeys(
        name.strip() for name in re.split(r"[，、,；;\n]+", row.reserved_for or "") if name.strip()
    )
    matches = []
    for name in objects or ("未填写",):
        if name in rules["exempt_objects"]:
            continue
        limit = rules["limits_by_object"].get(name, rules["default_days"])
        if duration > timedelta(days=limit):
            matches.append((name, limit))
    return duration.total_seconds() / 86400, matches


def load_rules():
    local = Path("/app/data/reservation_term_rules.json")
    path = local if local.exists() else Path(__file__).with_name("reservation_term_rules.json")
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    rules = load_rules()
    now = datetime.now(BEIJING)
    engine = create_engine(
        Path("/run/secrets/reservation_ods_url").read_text(encoding="utf-8").strip(),
        connect_args={"connect_timeout": 8, "read_timeout": 15},
    )
    with engine.connect() as connection:
        connection.exec_driver_sql("START TRANSACTION READ ONLY")
        latest = connection.execute(text("SELECT MAX(updatetime) FROM `预留单查询`")).scalar()
        rows = connection.execute(QUERY, {"now": now.replace(tzinfo=None)}).mappings().all()
    results = []
    for row in rows:
        days, matches = violations(row, rules)
        if not matches:
            continue
        reasons = "；".join(
            f"{name}（上限 {limit} 天，超出 {days - limit:.2f} 天）" for name, limit in matches
        )
        results.append(
            f"- {row.applicant or '未填写'}｜{row.number}｜"
            f"{row.starts_at:%Y-%m-%d %H:%M} 至 {row.ends_at:%Y-%m-%d %H:%M}"
            f"｜计划 {days:.2f} 天｜{reasons}"
        )
    print("# 预留期限超标提醒｜本地预览")
    print(f"\nBI 最新单头记录（北京时间）｜{latest}")
    print(f"\n检查 {len(rows)} 单，超标 {len(results)} 单。")
    print()
    print("\n".join(results))


if __name__ == "__main__":
    main()
