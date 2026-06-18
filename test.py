from pathlib import Path
import json
import paramiko
import asyncio

import sys
sys.path.insert(0, ".")

import json
from fastmcp import Client
from data_schema.grounding_context import GroundingContext
from data_schema.network_path import NetworkPathInfo

MCP_URL = "http://127.0.0.1:8002/mcp"

async def call_tool(name: str, args: dict | None = None):
    """Call a tool on the running MCP server and return its deserialized result."""
    async with Client(MCP_URL) as client:
        result = await client.call_tool(name, args)
    # FastMCP 3.x: result.data holds the deserialized Python object
    if result.data is not None:
        return result.data
    # Fallback: parse JSON from first text content block
    return json.loads(result.content[0].text)

print(f"MCP client ready  → {MCP_URL}")

async def main():
    #result = await call_tool("enable_gtp5g", {"node_ip": "192.168.122.50"})
    result = await call_tool("verify_smf_availability")
    print(result)


if __name__ == "__main__":
    asyncio.run(main())