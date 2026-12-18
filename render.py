"""Isolated page decoder. JSON on stdout. Never open a path supplied by a model."""

import base64
import io
import json
import math
import sys


def decode(raw, kind, index, rect, image):
    from PIL import Image

    x, y, r, b = rect
    result = {"crop": rect, "text": ""}
    if kind == ".pdf":
        import pypdfium2 as pdf

        doc = pdf.PdfDocument(raw)
        if not 1 <= index <= len(doc):
            raise ValueError("page count")
        page = doc[index - 1]
        w, h = page.get_size()
        if not 1 <= max(w, h) <= 1e6 or min(w, h) <= 0:
            raise ValueError("page dimensions")
        scale = min(7, (1500 if image else 480) / max(w * (r - x), h * (b - y)))
        bitmap = page.render(
            scale=scale,
            crop=(x * w, (1 - b) * h, (1 - r) * w, y * h),
            may_draw_forms=False,
        )
        pc = bitmap.get_posconv(page)
        a1, a2 = pc.to_page(0, 0)
        b1, b2 = pc.to_page(bitmap.width, bitmap.height)
        textpage = page.get_textpage()
        s = textpage.get_text_bounded(
            min(a1, b1), min(a2, b2), max(a1, b1), max(a2, b2)
        )
        result.update(
            unit="PDF points",
            size=[round(w, 2), round(h, 2)],
            pages=len(doc),
            rotation=page.get_rotation(),
            text=s.replace("\r\n", "\n")[:220000],
            long_text=len(s) > 220000,
        )
        if image:
            out = bitmap.to_pil().convert("RGB")
        textpage.close()
        bitmap.close()
        page.close()
        doc.close()
    else:
        Image.MAX_IMAGE_PIXELS = 22_000_000
        img = Image.open(io.BytesIO(raw))
        count = getattr(img, "n_frames", 1)
        if not 1 <= index <= count:
            raise ValueError("image sequence")
        img.seek(index - 1)
        w, h = img.size
        if w * h > 22_000_000:
            raise ValueError("pixel count")
        result.update(unit="pixels", pages=count, size=[w, h], rotation=0)
        if image:
            out = img.crop(
                (int(w * x), int(h * y), math.ceil(w * r), math.ceil(h * b))
            ).convert("RGB")
            out.thumbnail((1500, 1500))
        img.close()
    if image:
        buf = io.BytesIO()
        out.save(buf, format="JPEG", quality=88)
        result["jpeg"] = base64.b64encode(buf.getvalue()).decode()
        result["raster"] = out.size
    return result


def main():
    if sys.platform == "linux":
        import resource

        for key, cap in (
            (resource.RLIMIT_AS, 850 * 1024**2),
            (resource.RLIMIT_CPU, 16),
        ):
            _, hard = resource.getrlimit(key)
            resource.setrlimit(key, (cap if hard < 0 else min(cap, hard), hard))
    try:
        args = json.loads(sys.argv[1])
        data = sys.stdin.buffer.read(40 * 1024**2 + 1)
        if len(data) > 40 * 1024**2:
            raise ValueError("bytes")
        out = decode(data, *args)
        print(json.dumps(out, ensure_ascii=True))
    except Exception as e:
        print(json.dumps({"error": type(e).__name__}))


if __name__ == "__main__":
    main()
