"""
Phase 3 smoke test: spawn mcp-server-datahub as a stdio subprocess, list its
tools, call one against live DataHub. Run this BEFORE the full LLM agent
loop -- a broken subprocess spawn is much easier to diagnose here than
buried inside a tool_runner failure.

Usage:
    python -m scripts.check_mcp_connection
"""
import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.agent.mcp_tools import mcp_server_params


async def main() -> int:
    server_params = mcp_server_params()

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print(f"Connected. {len(tools.tools)} tools available:\n")
            for t in tools.tools:
                print(f"  - {t.name}")

            print("\n--- Calling get_lineage on the ride-hailing pipeline ---")
            lineage_tool = next((t for t in tools.tools if t.name == "get_lineage"), None)
            if lineage_tool is None:
                print("No get_lineage tool found; got:", [t.name for t in tools.tools])
                return 1

            result = await session.call_tool(
                lineage_tool.name,
                {
                    "urn": "urn:li:dataset:(urn:li:dataPlatform:snowflake,trust_layer_db.public.dynamic_pricing_decisions,PROD)",
                    "upstream": True,
                },
            )
            for item in result.content:
                text = getattr(item, "text", str(item))
                print(text[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
