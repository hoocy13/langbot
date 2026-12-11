"""Read-only brief generation for the scheduled LangBot workflow."""

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from personal_brief import build_message


mcp = FastMCP(
    "个人简报",
    host="0.0.0.0",
    port=8000,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["personal_brief:8000", "localhost:8000", "127.0.0.1:8000"],
    ),
)


@mcp.tool()
def generate_personal_brief() -> str:
    """Fetch current quotes and the current Weibo ranking, then format one brief."""
    return build_message()


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
