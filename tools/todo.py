"""Standalone personal to-do MCP service with SQLite persistence."""

import logging
import os
import sqlite3
from contextlib import closing, contextmanager

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

mcp = FastMCP(
    "个人待办",
    host="0.0.0.0",
    port=8000,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["todo:8000", "localhost:8000", "127.0.0.1:8000"],
        allowed_origins=[],
    ),
)


@contextmanager
def connect():
    with closing(sqlite3.connect(os.environ["TODO_DB"], timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS todos (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'completed'))
        )""")
        yield db


@mcp.tool()
def todo_add(title: str) -> dict:
    """仅当用户明确要求记下或新增待办时使用。保留用户原文中的时间和事项。"""
    title = title.strip()
    if not 1 <= len(title) <= 500:
        return {"ok": False, "reason": "待办内容须为 1 到 500 字。"}
    try:
        with connect() as db:
            item_id = db.execute("INSERT INTO todos (title) VALUES (?)", (title,)).lastrowid
    except sqlite3.Error as error:
        logging.exception("Failed to add to-do")
        return {"ok": False, "reason": f"数据库写入失败：{error}"}
    return {"ok": True, "item": {"id": item_id, "title": title, "status": "pending"}}


@mcp.tool()
def todo_list(status: str = "all") -> dict:
    """仅在用户查询待办或需要定位待办编号时使用。status 可为 all、pending、completed。"""
    if status not in ("all", "pending", "completed"):
        return {"ok": False, "reason": "待办状态无效。"}
    try:
        with connect() as db:
            rows = db.execute(
                "SELECT id, title, status FROM todos WHERE ? = 'all' OR status = ? ORDER BY id",
                (status, status),
            ).fetchall()
    except sqlite3.Error as error:
        logging.exception("Failed to list to-dos")
        return {"ok": False, "reason": f"数据库读取失败：{error}"}
    return {"ok": True, "items": [dict(row) for row in rows]}


@mcp.tool()
def todo_complete(item_id: int) -> dict:
    """仅当用户要求标完成且已确定对应待办的实际编号时使用。重复完成返回当前状态。"""
    if not 1 <= item_id <= 2**63 - 1:
        return {"ok": False, "reason": "待办编号无效。"}
    try:
        with connect() as db:
            db.execute("UPDATE todos SET status = 'completed' WHERE id = ?", (item_id,))
            row = db.execute("SELECT id, title, status FROM todos WHERE id = ?", (item_id,)).fetchone()
    except sqlite3.Error as error:
        logging.exception("Failed to complete to-do")
        return {"ok": False, "reason": f"数据库更新失败：{error}"}
    if row is None:
        return {"ok": False, "reason": f"找不到编号 {item_id} 的待办。"}
    return {"ok": True, "item": dict(row)}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
