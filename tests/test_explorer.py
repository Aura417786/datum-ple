import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lab.explorer import dataset, grade, render


class Explorer(unittest.TestCase):
    def test_grading_switch(self):
        r = dataset()
        self.assertEqual(len(r["tasks"]), 32)
        for k, gold in {
            "qwen": [(17, 17), (23, 24)],
            "granite": [(4, 13), (7, 24)],
        }.items():
            for arm, wanted in zip(["short", "bound"], gold, strict=True):
                rows = r["rows"][k][arm]
                self.assertEqual(
                    [x["case"] for x in rows], [s["name"] for s in r["tasks"]]
                )
                self.assertEqual(
                    tuple(
                        sum(
                            grade(info, task, on)
                            for info, task in zip(rows, r["tasks"], strict=True)
                        )
                        for on in (True, False)
                    ),
                    wanted,
                )
                for task, item in zip(r["tasks"], rows, strict=True):
                    self.assertEqual(grade(item, task, True), item["grade"]["ok"])
                    for flag in ("targets", "intact", "opened"):
                        self.assertFalse(
                            grade(
                                {**item, "grade": {**item["grade"], flag: False}},
                                task,
                                False,
                            )
                        )
                    self.assertFalse(
                        grade({**item, "frames": {"done": 1, "error": 1}}, task, False)
                    )
                    if not task["outputs"]:
                        self.assertEqual(grade(item, task, False), item["grade"]["ok"])

    def test_single_page(self):
        with TemporaryDirectory() as output:
            p = Path(output) / "lab.html"
            render(p)
            body = p.read_text("utf8")
            self.assertFalse("#DATASET#" in body)
            self.assertIn('id="ledger"', body)
            self.assertNotIn("<script src=", body)
            self.assertNotIn("http://127.", body)
            with self.assertRaises(FileExistsError):
                render(p)
