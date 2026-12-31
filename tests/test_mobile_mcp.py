"""Exercise the optional MCP transport across a real stdio subprocess."""

import asyncio
import importlib.util
import json
import sys
import unittest
from pathlib import Path


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK unavailable")
class MobileMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_round_trip(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "rua.agents.mobile_demo", "--mcp"],
            env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        )
        async with asyncio.timeout(20), stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                catalog = await client.list_tools()
                self.assertEqual(
                    {item.name for item in catalog.tools},
                    {"rua_capabilities", "rua_deliver", "rua_status", "rua_cancel"},
                )
                result = await client.call_tool("rua_capabilities", {})
                caps = result.structuredContent
                self.assertEqual(json.loads(result.content[0].text), caps)
                self.assertEqual(caps["mode"], "demo")
                session = {"session": caps["session"]}
                request = dict(session, goal_id=caps["goals"][0]["goal_id"])
                bad = await client.call_tool("rua_deliver", dict(request, primitive="walk"))
                self.assertTrue(bad.isError)
                receipt = await client.call_tool("rua_deliver", request)
                self.assertFalse(receipt.isError)
                while True:
                    result = await client.call_tool("rua_status", session)
                    self.assertFalse(result.isError)
                    if result.structuredContent["status"] == "unknown":
                        break
                    await asyncio.sleep(0.05)
