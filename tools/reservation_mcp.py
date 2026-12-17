"""Private MCP service for a current read-only reservation reminder."""

from datetime import datetime
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from reservation_expiry_preview import BEIJING, build_reminder


engine = create_engine(
    Path("/run/secrets/reservation_ods_url").read_text(encoding="utf-8").strip(),
    pool_pre_ping=True,
    connect_args={"connect_timeout": 8, "read_timeout": 15},
)
mcp = FastMCP(
    "预留单提醒",
    host="0.0.0.0",
    port=8000,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["reservation-reminder:8000"],
    ),
)


@mcp.tool()
def generate_reservation_reminder() -> str:
    """Query the latest BI snapshot for reservations expiring today or tomorrow."""
    today = datetime.now(BEIJING).date()
    try:
        return build_reminder(engine, today, "预留单到期提醒")
    except SQLAlchemyError:
        return f"预留单到期提醒｜{today}\n暂未查到最新 BI 数据，请稍后在 BI 核对。"


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
