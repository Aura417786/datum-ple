import base64
import io
import unittest

from PIL import Image

from bundle import FormatError
from documents import view
from tests.test_bundle import archive


def drawing():
    text = b"BT /F1 16 Tf 30 280 Td (A3 CL 245 mm) Tj 0 -240 Td (B9 CL 128 mm) Tj ET"
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 320]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        b"<</Length "
        + str(len(text)).encode()
        + b">>\nstream\n"
        + text
        + b"\nendstream",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for i, x in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n".encode() + x + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(
        f"{x:010} 00000 n \n".encode() for x in offsets
    )
    return (
        pdf
        + b"trailer <</Size 6/Root 1 0 R>>\nstartxref\n"
        + str(xref).encode()
        + b"\n%%EOF\n"
    )


class Drawing(unittest.IsolatedAsyncioTestCase):
    async def test_text_and_tile(self):
        info, preview = await view(drawing(), "drawing.pdf", 1, [0, 0, 0.5, 0.5], True)
        self.assertEqual(info["pages"], 1)
        self.assertIn("A3 CL 245 mm", info["text"])
        self.assertNotIn("128", info["text"])
        with Image.open(io.BytesIO(base64.b64decode(preview))) as im:
            self.assertGreater(im.width, im.height)
            self.assertEqual(im.format, "JPEG")
            self.assertLess(im.getextrema()[0][0], 50)

    async def test_images_and_limits(self):
        buf = io.BytesIO()
        Image.new("RGB", (300, 220), "orange").save(buf, "PNG")
        info, image = await view(buf.getvalue(), "p.png", 1, None, True)
        self.assertEqual(info["size"], [300, 220])
        self.assertTrue(image)
        for page, crop in [
            (1, [0, 0, 2, 1]),
            (0, None),
            (1, [1, 1, 1, 1]),
            (3, None),
            (1, [0, 0, float("nan"), 0.5]),
        ]:
            with self.subTest(crop=crop, page=page), self.assertRaises(FormatError):
                await view(drawing(), "x.pdf", page, crop, True)
        with self.assertRaises(FormatError):
            await view(b"oops", "x.pdf", 1, None, False)

    async def test_office(self):
        rows = archive(
            (
                "xl/worksheets/sheet1.xml",
                '<worksheet><sheetData><row><c r="A4" t="s"><v>0</v></c><c r="B4"><f>8+1</f><v>9</v></c></row></sheetData></worksheet>',
            ),
            (
                "xl/workbook.xml",
                '<workbook><sheets><sheet name="Tape" sheetId="2"/></sheets></workbook>',
            ),
            ("xl/sharedStrings.xml", "<sst><si><t>Cost</t></si></sst>"),
        )
        info, _ = await view(rows, "e.xlsx", 1, None, False)
        for expected in ("A4", "B4", "Cost", "8+1", "9"):
            self.assertIn(expected, info["text"])
        doc = archive(
            (
                "word/document.xml",
                '<w:doc xmlns:w="doc"><w:p><w:t>Issue 3</w:t></w:p></w:doc>',
            )
        )
        self.assertIn(
            "Issue 3", (await view(doc, "spec.docx", 1, None, False))[0]["text"]
        )

    async def test_zip_member(self):
        raw = archive(("input/A3.pdf", drawing()))
        info, _ = await view(raw, "inputs.zip!input/A3.pdf", 1, None, False)
        self.assertIn("128 mm", info["text"])
        with self.assertRaises(FormatError):
            await view(raw, "inputs.zip!other.pdf", 1, None, True)
