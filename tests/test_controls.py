import json
import unittest

from bundle import FormatError
from controls import Console, help_set
from delivery import Project
from tests.test_delivery import Client
from tests.test_documents import drawing


class MockClient(Client):
    def __init__(self):
        super().__init__()
        self.mcp_servers = [{"name": "work", "url": "http://127.0.0.1:8965/local"}]
        self.events = []

    async def http(self, url, method, headers, body, timeout_sec):
        d = json.loads(body)
        self.events.append((d, headers, url))
        method = d["method"]
        if method == "initialize":
            info = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "local"}}
            return {
                "headers": {"Mcp-Session-Id": "room"},
                "status": 200,
                "body": json.dumps({"id": d["id"], "result": info}).encode(),
            }
        if method == "notifications/initialized":
            return {"headers": {}, "status": 202, "body": b""}
        if method == "tools/list":
            if "cursor" in d["params"]:
                info = {
                    "tools": [
                        {
                            "name": "lookup_sheet",
                            "description": "Find drawing detail",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"sheet": {"type": "string"}},
                            },
                        }
                    ]
                }
            else:
                info = {
                    "tools": [{"name": "office_export", "description": "PDF output"}],
                    "nextCursor": "2",
                }
        elif method == "tools/call":
            info = {"content": [{"type": "text", "text": "Z14 clearance 260 mm"}]}
        else:
            raise ValueError(method)
        encoded = json.dumps({"jsonrpc": "2.0", "id": d["id"], "result": info})
        return {
            "status": 200,
            "body": ("event: message\ndata: " + encoded + "\n\n").encode(),
            "headers": {},
        }


class DeskTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.s = MockClient()
        self.c = Console(Project(self.s))

    async def test_pages(self):
        self.s.disk.files["/app/test.pdf"] = drawing()
        info, image = await self.c.use(
            "inspect", {"path": "test.pdf", "image": True, "crop": [0, 0, 1, 0.5]}
        )
        self.assertIn("245", info["text"])
        self.assertTrue(image)
        self.assertTrue(info["source"].startswith("s"))
        info, _ = await self.c.use("inspect", {"path": "test.pdf", "query": "128"})
        self.assertIn("128", info["text"])
        self.assertTrue(info["matches"])

    async def test_app(self):
        listing, _ = await self.c.use("apps", {"query": "drawing"})
        self.assertIn("lookup_sheet", str(listing))
        self.assertEqual(listing["matches"][0]["name"], "lookup_sheet")
        item, _ = await self.c.use("apps", {"tool": "lookup_sheet", "server": "work"})
        self.assertIn("properties", str(item))
        response, _ = await self.c.use(
            "apps", {"tool": "lookup_sheet", "server": "work", "args": {"sheet": "z14"}}
        )
        self.assertIn("260 mm", response["text"])
        self.assertTrue(response["source"].startswith("s"))
        self.assertEqual(
            [d[0]["method"] for d in self.s.events],
            [
                "initialize",
                "notifications/initialized",
                "tools/list",
                "tools/list",
                "tools/call",
            ],
        )
        self.assertEqual(self.s.events[-1][1]["Mcp-Session-Id"], "room")
        self.assertEqual(self.s.events[-1][1]["MCP-Protocol-Version"], "2025-06-18")
        with self.assertRaises(FormatError):
            await self.c.use(
                "apps", {"server": "outside", "tool": "custom", "args": {}}
            )

    async def test_only_task(self):
        await self.c.use("scratch", {"path": "sub/x.txt", "content": "in here"})
        res, _ = await self.c.use("inspect", {"path": "sub/x.txt", "draft": True})
        self.assertIn("in here", res["text"])
        res, _ = await self.c.use("compute", {"python": "print(3)"})
        self.assertEqual(res["exit_code"], 126)
        self.assertIn("print(3)", self.s.disk.commands[-1])
        for params in (
            {"shell": "curl https://example.com"},
            {"python": "open('/tests/secret.csv')"},
            {"shell": "cat /app/.env"},
            {"shell": "cat ../artifacts/manifest.json"},
            {"shell": "env"},
            {"shell": "find / -name check.py"},
        ):
            with self.assertRaises(FormatError):
                await self.c.use("compute", params)
        for forbidden in ("compute", "scratch", "plan", "offer", "deliver"):
            with self.assertRaises(FormatError):
                await self.c.use(forbidden, {}, limited=True)

    async def test_tool_shape(self):
        self.assertEqual(
            {r["function"]["name"] for r in help_set(False)},
            {
                "plan",
                "offer",
                "inspect",
                "compute",
                "scratch",
                "apps",
                "status",
                "quantity",
                "deliver",
            },
        )
        self.assertEqual(
            {r["function"]["name"] for r in help_set(True)},
            {"inspect", "status", "quantity"},
        )
