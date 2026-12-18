import io
import unittest
import warnings
import zipfile

from bundle import Files, FormatError, output_path, parse_json, proof_path


def archive(*pairs):
    fp = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(fp, "w", zipfile.ZIP_DEFLATED) as z:
        warnings.simplefilter("ignore")
        for name, data in pairs:
            z.writestr(name, data)
    return fp.getvalue()


class DocumentTests(unittest.TestCase):
    def test_real_bytes(self):
        data = archive(
            ("a.txt", "one"),
            ("takeoff.csv", "item,cost\nx,12\nz,3\n"),
            ("data.json", '{"x/y":[1,2.5]}'),
        )
        files = Files({"bundle": "/app/files/submission.zip"}, {"bundle": data})
        self.assertEqual(files.fetch("bundle!takeoff.csv#/cost"), ["12", "3"])
        self.assertEqual(files.fetch("bundle!takeoff.csv#/1/item"), "z")
        self.assertEqual(files.fetch("bundle!data.json#/x~1y/0"), 1)
        self.assertEqual(files.fetch("bundle!a.txt#"), "one")
        self.assertEqual(len(files.digest), 64)
        self.assertNotEqual(
            files.digest,
            Files({"bundle": "/app/files/plan.zip"}, {"bundle": data}).digest,
        )
        self.assertEqual(files.kind["bundle"], "zip")
        for address in (
            "foo#",
            "bundle!not-here#/bad",
            "bundle!takeoff.csv#/-1/item",
            "bundle!/bad",
            "bundle!../no",
            "bundle!data.json#/x~1y/00",
            "bundle!/",
            "bundle!data.json#x",
        ):
            with self.subTest(address=address), self.assertRaises(FormatError):
                files.fetch(address)

    def test_reject_bad_files(self):
        bads = [
            ("a.json", b'{"name":1,"name":2}'),
            ("a.json", b'{"x":NaN}'),
            ("a.json", b"[1,]"),
            ("a.json", b"\xff"),
            ("a.csv", b"a,b\n1\n"),
            ("a.csv", b"a,a\n1,2\n"),
            ("a.csv", b'"bad\n'),
            ("a.py", b"def mix(:\n"),
            ("a.py", b"return 1"),
            ("a.txt", b"  \n"),
            ("a.md", b"no\x00"),
            ("a.pdf", b"%PDF-1.5"),
            ("a.ifc", b"hello"),
            ("a.png", b"{ }"),
            ("a.xml", b"<xml>"),
            ("a.zip", b"broken"),
            ("a.zip", archive()),
            ("a.zip", archive(("../slip.txt", "x"))),
            ("a.zip", archive(("/file", "ab"))),
            ("a.zip", archive(("a.txt", "a"), ("a.txt", "b"))),
            ("a.zip", archive(("a.txt", "a"), ("A.TXT", "b"))),
            ("a.zip", archive(("a", b""), ("a/k", "k"))),
            ("a.xlsx", archive(("x", "1"))),
            ("a.zip", archive(("a.csv", "x,x\n1,2"))),
            ("a.zip", archive(("x.exe", b"hi"), ("a.json", b"{bad}"))),
        ]
        for name, body in bads:
            with self.subTest(name=name, body=body[:5]), self.assertRaises(FormatError):
                Files({"a": "/app/" + name}, {"a": body})

    def test_path_policy(self):
        self.assertEqual(output_path("output/a.txt", "/app"), "/app/output/a.txt")
        self.assertEqual(
            output_path("/filesystem/Area 3/bundle.zip", "/app"),
            "/filesystem/Area 3/bundle.zip",
        )
        for dest in (
            "/etc/cron",
            "../user",
            "/app/../data",
            "/app/tests/a.txt",
            "/app/.env",
            "/app/.git/config",
            "/app/tools/.apps_data/msg",
            "/app/a//b",
            "/app/a/",
            "/app/x\nfile",
            "/app/runs/artifacts/a",
            "C:\\folder\\f",
            "/app/grader/result.py",
        ):
            with self.subTest(dest=dest), self.assertRaises(FormatError):
                output_path(dest, "/app")
        for path in (
            "/tests/file",
            "/app/.env",
            "/app/solution.sh/../xx",
            "/app/grader/expected.csv",
            "/app/artifacts/answer.md",
            "/proc/self/cmdline",
        ):
            with self.subTest(path=path), self.assertRaises(FormatError):
                proof_path(path, "/app")
        self.assertEqual(proof_path("drawings/A2.pdf", "/app"), "/app/drawings/A2.pdf")

    def test_csv_bom_and_quoted_commas(self):
        files = Files(
            {"s": "/app/quote.csv"},
            {"s": '\ufeffid,grade\r\nx,"two,three"\r\n'.encode()},
        )
        self.assertEqual(files.fetch("s#/0/grade"), "two,three")
        for raw in ("Infinity", '{"foo": 1, "foo": 9}', '{"x":"\\ud800"}'):
            with self.assertRaises(FormatError):
                parse_json(raw)

    def test_path_keys_and_read_only(self):
        plan = {"one": "/app/day.md"}
        items = {"one": b"OK"}
        obj = Files(plan, items)
        plan["one"] = "/app/after.md"
        items["one"] = b"CHANGED"
        self.assertEqual(obj.fetch("one"), "OK")
        self.assertEqual(obj.paths["one"], "/app/day.md")
        with self.assertRaises(TypeError):
            obj.payloads["one"] = b"hack"
