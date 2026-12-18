import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import transact


def sha(x):
    return hashlib.sha256(x).hexdigest()


class AtomicTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.out = self.root / "output"
        self.temp = self.root / "inbox"
        self.out.mkdir()
        self.temp.mkdir()
        self.rows = []
        for i in range(3):
            src = self.temp / str(i)
            dst = self.out / f"{i}.txt"
            dst.write_bytes(f"old{i}".encode())
            src.write_bytes(f"new{i}".encode())
            self.rows.append(
                dict(
                    src=str(src),
                    dst=str(dst),
                    old=sha(dst.read_bytes()),
                    sha256=sha(src.read_bytes()),
                )
            )

    def inspect(self, value="old"):
        self.assertEqual(len(list(self.out.iterdir())), 3)
        for i, x in enumerate(self.rows):
            self.assertEqual(Path(x["dst"]).read_bytes(), f"{value}{i}".encode())

    def test_previous_commit_is_preserved(self):
        self.rows[-1]["sha256"] = sha(b"wrong")
        with self.assertRaises(ValueError):
            transact.publish(self.rows)
        self.inspect()

    def test_compare_and_swap(self):
        self.rows[-1]["old"] = sha(b"changed")
        with self.assertRaises(ValueError):
            transact.publish(self.rows)
        self.inspect()

    def test_new_destination_requires_consent_to_replace(self):
        self.rows[0]["old"] = None
        with self.assertRaises(ValueError):
            transact.publish(self.rows)
        self.inspect()

    def test_all_and_idempotent(self):
        result = transact.publish(self.rows)
        self.assertEqual(result["hashes"], [x["sha256"] for x in self.rows])
        self.inspect("new")
        self.assertEqual(transact.publish(self.rows)["changed"], 0)
        self.inspect("new")

    def test_restore_after_partial_commit(self):
        original = os.replace
        events = []

        def broken(a, b):
            events.append(str(b))
            if len(events) == 2:
                raise OSError("simulated interrupted I/O")
            return original(a, b)

        with patch("transact.os.replace", broken):
            with self.assertRaises(OSError):
                transact.publish(self.rows)
        self.assertEqual(len(events), 3)
        self.inspect()

    def test_detect_after_write_corruption(self):
        original = os.replace
        events = []

        def bad_bytes(a, b):
            events.append(str(b))
            original(a, b)
            if len(events) == 1:
                Path(b).write_bytes(b"corrupt")

        with patch("transact.os.replace", bad_bytes):
            with self.assertRaises((ValueError, OSError)):
                transact.publish(self.rows)
        self.inspect()

    def test_new_path_rollback(self):
        self.rows[0]["old"] = None
        Path(self.rows[0]["dst"]).unlink()
        original = os.replace

        def broken(a, b):
            if str(b) == self.rows[1]["dst"]:
                raise OSError("fail")
            return original(a, b)

        with patch("transact.os.replace", broken):
            with self.assertRaises(OSError):
                transact.publish(self.rows)
        self.assertFalse(Path(self.rows[0]["dst"]).exists())
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_no_alias_or_duplicate(self):
        with self.assertRaises(ValueError):
            transact.publish(self.rows + self.rows[:1])
        self.inspect()
