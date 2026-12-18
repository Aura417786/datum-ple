import csv
import io
import json
import unittest

from lab.space import Space
from lab.specimens import OUT, REF, design, grade, questions


class Fixtures(unittest.TestCase):
    def test_self_and_damage(self):
        self.assertEqual(len(set(design()["order"])), 32)
        for spec in questions():
            with self.subTest(spec["name"]):
                f = Space()
                for k, v in spec["inputs"].items():
                    f.files[REF + k] = v.encode()
                    self.assertIn(REF + k, spec["task"])
                for key, (kind, value) in spec["outputs"].items():
                    if kind == "csv":
                        buf = io.StringIO()
                        csv.writer(buf).writerows(value)
                        value = buf.getvalue()
                    elif kind == "json":
                        value = json.dumps(value)
                    self.assertIn(key, spec["task"])
                    f.files[OUT + key] = value.encode()
                ans = spec["answer"] or ""
                if spec["inputs"]:
                    self.assertFalse(grade(spec, f, ans)["ok"])
                    for k in spec["inputs"]:
                        f.read(REF + k)
                self.assertTrue(grade(spec, f, ans)["ok"])
                if spec["outputs"]:
                    f.files[OUT + next(iter(spec["outputs"]))] = b"?"
                else:
                    ans = "answer " + ans
                self.assertFalse(grade(spec, f, ans)["ok"])

    def test_arithmetic(self):
        by = {s["name"]: s for s in questions()}
        for name, v in dict(
            border=1250 - 2 * 8,
            speed=14 * 35 * 6 * 10 // 60,
            reels=14 * 30 // 10 + 3 * 2,
            pieces=212 // 31,
            tax=round(240 * 3 * 0.85) / 100,
            density=52 / (0.08 * 10000),
            supply=(2 * 125 - 3 * 35) / 100,
        ).items():
            self.assertEqual(str(v), by[name]["answer"])
