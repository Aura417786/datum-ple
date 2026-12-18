import asyncio
import json
import unittest

from lab.smoke import check, items, run_one
from lab.wire import Stub


class NativeTests(unittest.IsolatedAsyncioTestCase):
    async def test_grade(self):
        self.assertFalse(check("copy", {}, "P-109", [])["ok"])
        self.assertTrue(
            check("copy", {"/app/output/tag.txt": b"P-109"}, "ok", [])["ok"]
        )
        self.assertFalse(
            check("copy", {"/app/output/tag.txt": b"P-109\n"}, "ok", [])["ok"]
        )
        self.assertTrue(
            check(
                "application",
                {"/app/output/color.txt": b"AQUA-19"},
                "ok",
                ["tools/call"],
            )["ok"]
        )
        self.assertFalse(
            check("application", {"/app/output/color.txt": b"AQUA-19"}, "ok", [])["ok"]
        )
        self.assertTrue(check("text", {}, "81", [])["ok"])
        self.assertFalse(check("text", {}, "81 mm", [])["ok"])
        self.assertTrue(
            check(
                "unit",
                {"/app/output/parts.csv": b"id,mm,usd\nB,125,3\nC,120,2\n"},
                "ok",
                [],
            )["ok"]
        )
        self.assertTrue(
            check(
                "drawing",
                {"/app/output/part.json": b'{"width_mm": 135, "revision":"D"}'},
                "ok",
                [],
            )["ok"]
        )
        self.assertFalse(
            check(
                "drawing",
                {"/app/output/part.json": b'{"width_mm": 153, "revision":"D"}'},
                "ok",
                [],
            )["ok"]
        )
        self.assertTrue(
            check(
                "joint",
                {
                    "/app/output/lot.csv": b"id,quantity\nK,2\n",
                    "/app/output/total.txt": b"5.00",
                },
                "ok",
                [],
            )["ok"]
        )
        self.assertEqual(len(items()), 6)

    async def test_real_socket_and_mock_model(self):
        stub = Stub("applications")
        http = await asyncio.start_server(stub.route, "127.0.0.1", 0)
        async with http:
            port = http.sockets[0].getsockname()[1]
            row = await run_one("application", "loopback-example", port, None)
        self.assertFalse(stub.errors)
        self.assertEqual(row["frames"]["done"], 1)
        self.assertTrue(row["grade"]["ok"])
        self.assertNotIn("AQUA-19", json.dumps(row))
