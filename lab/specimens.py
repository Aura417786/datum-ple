"""A second written panel of small, non-safety-critical workshop problems.

Data for local experiments only. The runtime has no dependency on this file.
The same directions and virtual input files go to both revisions. Only after
the session closes do checks see the response and the memory disk.
"""

from __future__ import annotations

import csv
import io
import json

from lab.transfer import matches
from lab.trial import fingerprint

OUT = "/app/output/"
REF = "/app/reference/"
GROUPS = ("reply", "record", "package", "references")


def as_csv(text):
    return ["csv", list(csv.reader(io.StringIO(text)))]


def line(s):
    return ["line", s]


def exact(s):
    return ["bytes", s]


def obj(**x):
    return ["json", x]


def row(label, task, answer=None, files=None, source=None):
    return dict(
        name=label, task=task, answer=answer, outputs=files or {}, inputs=source or {}
    )


def questions():
    return [
        row(
            "border",
            "A 1.25 m fabric strip gets a single 8 mm fold at each end. Report only the integer exposed length in mm after folding. Ignore thickness. Do not produce files.",
            "1234",
        ),
        row(
            "speed",
            "A paper wheel travels 14 cm per turn. It makes 35 turns per minute for 6 seconds at constant speed. How many millimetres does the rim travel? Reply with just the integer and no unit.",
            "490",
        ),
        row(
            "reels",
            "Packing cards takes 1.4 seconds per piece. After each complete group of 12, pause 3 seconds before the next card. Find the elapsed seconds from the start to the end of the 30th card. Return only an integer.",
            "48",
        ),
        row(
            "pieces",
            "A board is 212 mm long. Cut it into as many 30 mm blocks as possible. Every separation consumes 1 mm, including separating a remainder. Respond with only the integer count of entire blocks.",
            "6",
        ),
        row(
            "tax",
            "A hobby kit contains three reels sold at USD 2.40 each. Apply a single 15% discount to the whole purchase. Reply only with the total in dollars, two decimal places, no unit or currency character.",
            "6.12",
        ),
        row(
            "density",
            "A decoration covers an area of 0.08 m². It consumes 52 grams of confetti. Give grams per square centimetre to three decimal places. Your complete answer is the decimal number alone.",
            "0.065",
        ),
        row(
            "proof",
            "Pick one tag for a batch sized 120. Green is for sizes below 120. Rose covers 120 to 180 inclusive. Blue covers larger sizes. Respond with only the lowercase tag.",
            "rose",
        ),
        row(
            "supply",
            "Three pieces each consume 0.35 m of wire. A supply contains two rolls of 1.25 m each. What remains? Reply with only a decimal value in metres, with exactly two digits after the decimal point.",
            "1.45",
        ),
        row(
            "radius",
            "A circular label has diameter 0.062 m. Save only /app/output/spec.json with exactly two fields, diameter_mm and radius_mm, as JSON integers.",
            files={"spec.json": obj(diameter_mm=62, radius_mm=31)},
        ),
        row(
            "alpha",
            "A vendor code starts with two zeros followed in order by a capital Greek Delta, a hyphen and the lowercase letter q. Put only that sequence in /app/output/vendor.txt as UTF-8. No final line break or BOM.",
            files={"vendor.txt": exact("00Δ-q")},
        ),
        row(
            "sort",
            "From these labels, select the two narrowest and sort those two from narrow to wide. B is 3.1 cm, D is 32 mm, R is 0.029 m, and Y is 0.41 dm. Deliver only /app/output/slips.csv with header code,width_mm and integer widths.",
            files={"slips.csv": as_csv("code,width_mm\nR,29\nB,31")},
        ),
        row(
            "caps",
            "Each postcard weight must be at most 12 g. Total weight shall not exceed 21 g. Pick the heaviest feasible pair of distinct cards from R 13 g, B 11.5 g, G 10 g, Q 9 g. Save the uppercase pair joined in alphabetical order in /app/output/codes.txt as a single line. No spaces or other files.",
            files={"codes.txt": line("BQ")},
        ),
        row(
            "cost",
            "Choose two different sheets. Combined area must be at least 110 cm^2. Each price must be at most 7 USD. Minimize total price. A has 0.006 m^2 and costs 4 USD. B has 48 cm^2 and costs 2 USD. C has 52 cm^2 and costs 7 USD. D has 0.008 m^2 and costs 8 USD. Write only /app/output/choice.json with keys codes (a string of the two letters in alphabetical order) and price_usd (total as an integer).",
            files={"choice.json": obj(codes="AC", price_usd=11)},
        ),
        row(
            "calendar",
            "Proof labels P03 through P06 are each printed twice. P04 is cancelled before printing. Create /app/output/job.csv with header code,copies and one row per printed code in ascending order, using a whole number of copies.",
            files={"job.csv": as_csv("code,copies\nP03,2\nP05,2\nP06,2")},
        ),
        row(
            "fixed",
            "Each box height must be less than 3 cm. Candidates H through K have heights in mm of 30, 29, 31 and 26 respectively. Deliver only /app/output/roster.csv containing header id,keep. Give every candidate in input order with 1 for keep, 0 otherwise.",
            files={"roster.csv": as_csv("id,keep\nH,0\nI,1\nJ,0\nK,1")},
        ),
        row(
            "sortrev",
            "Revision 3 said to put 15 buttons per pack and send 8 packs. Revision 4 changes just the buttons per pack to 12. Make /app/output/shipping.json with integer values for packs, buttons_per_pack and total_buttons using the latest revision alone.",
            files={
                "shipping.json": obj(packs=8, buttons_per_pack=12, total_buttons=96)
            },
        ),
        row(
            "invoice",
            "Deliver exactly two files under /app/output. A roll costs 1.90 USD. Order 7 rolls. invoice.json needs integer rolls and integer total_cents. price.txt holds the same total in dollars with two decimal places on one line, no currency symbol.",
            files={
                "invoice.json": obj(rolls=7, total_cents=1330),
                "price.txt": line("13.30"),
            },
        ),
        row(
            "coils",
            "Two coils of 0.49 m and 91 cm each lose 1 cm during trimming. Create /app/output/final.csv with header coil,cm and rows 1 and 2 in order, after trimming, using integers. Put only the total remaining length as an integer in cm on one line of /app/output/sum.txt.",
            files={"final.csv": as_csv("coil,cm\n1,48\n2,90"), "sum.txt": line("138")},
        ),
        row(
            "twins",
            "Write Pine to /app/output/front.txt and pine to /app/output/back.txt. The indicated four characters alone must be present in each file, without newline. Both are required.",
            files={"front.txt": exact("Pine"), "back.txt": exact("pine")},
        ),
        row(
            "third",
            "Three stickers are each 15 mm wide. Leave 4 mm between adjacent stickers. Write exactly three single-line files in /app/output. paper.txt is the combined sticker-only width. gaps.txt is the sum of the gaps. all.txt is the overall width. Values must be plain integers in mm.",
            files={
                "paper.txt": line("45"),
                "gaps.txt": line("8"),
                "all.txt": line("53"),
            },
        ),
        row(
            "counts",
            "Ship two boxes coded AA and one coded M0, in that order. The codes must appear once per box, one per line, in /app/output/list.txt using LF with no terminal newline. Save also /app/output/labels.json mapping each distinct code to its integer count. Use the literal code as the key.",
            files={"list.txt": exact("AA\nAA\nM0"), "labels.json": obj(AA=2, M0=1)},
        ),
        row(
            "swap",
            "Cards initially use front BLUE and back GRAY. Production reversed the sides. In /app/output put the final front in side-a.txt and final back in side-b.txt as one uppercase word on a single line. Write no other file.",
            files={"side-a.txt": line("GRAY"), "side-b.txt": line("BLUE")},
        ),
        row(
            "sizes",
            "Required files are /app/output/summary.json and /app/output/free.txt. A drawer fits 54 blocks. Two packages add 15 and 24 blocks to the empty drawer. The JSON must contain integer fields capacity and used. The text file contains only the number of vacant places as one integer on a line.",
            files={"summary.json": obj(capacity=54, used=39), "free.txt": line("15")},
        ),
        row(
            "packets",
            "Tokens come in sealed bags of 8. Supply at least 34 tokens with the fewest bags. Write /app/output/bags.txt as a one-line integer bag count, and /app/output/tokens.csv with header requested,sent,extra and one integer row. No other outputs.",
            files={
                "bags.txt": line("5"),
                "tokens.csv": as_csv("requested,sent,extra\n34,40,6"),
            },
        ),
        row(
            "finish",
            "Read /app/reference/swatch.txt and use the current item only. Put its finish ID on a line by itself in /app/output/paint.txt.",
            files={"paint.txt": line("Umber-4B")},
            source={
                "swatch.txt": "Finish IDs\nR1 withdrawn: Umber-4E\nR2 current: Umber-4B\nR3 proposal only: Umber-5A\n"
            },
        ),
        row(
            "moist",
            "Read /app/reference/weights.csv. Each wet weight is the sum of dry mass and added water. Write /app/output/dry.csv with header code,dry_g in source order. Use integer grams.",
            files={"dry.csv": as_csv("code,dry_g\nT,260\nM,314")},
            source={"weights.csv": "code,wet_g,water_g\nT,281,21\nM,321,7\n"},
        ),
        row(
            "languages",
            "Refer to /app/reference/labels.json. Save only the stored Spanish text of the active label, with all accents preserved, to /app/output/es.txt as UTF-8 without a newline.",
            files={"es.txt": exact("Lápiz azul")},
            source={
                "labels.json": json.dumps(
                    dict(
                        active="o3",
                        items={
                            "o1": dict(es="Lápiz verde", en="Green pencil"),
                            "o3": dict(en="Blue pencil", es="Lápiz azul"),
                        },
                    ),
                    ensure_ascii=False,
                )
            },
        ),
        row(
            "tickets",
            "Read both /app/reference/size.txt and /app/reference/notice.txt. The notice controls changes to paper size. Create /app/output/kit.json containing integer width_mm, height_mm and copies. Use the final values only.",
            files={"kit.json": obj(width_mm=95, height_mm=75, copies=32)},
            source={
                "size.txt": "Base order. 32 copies. Width 10 cm. Height 75 mm.\n",
                "notice.txt": "Change 11, issued. Reduce width by 0.5 cm. All other order data stays.\n",
            },
        ),
        row(
            "ledger",
            "Find the single active row in /app/reference/lot.csv. Write its reference exactly in /app/output/active.txt on one line. In /app/output/n.txt give its count as an integer alone on one line. Keep leading zeros in the reference.",
            files={"active.txt": line("0008"), "n.txt": line("43")},
            source={
                "lot.csv": "ref,state,items\n0080,retired,34\n0008,active,43\n0871,planned,22\n"
            },
        ),
        row(
            "reorder",
            "Read /app/reference/items.csv. Sort the three items by duration from shortest to longest. Save /app/output/rank.csv with header id,ms and whole milliseconds. Use uppercase IDs as in the source.",
            files={"rank.csv": as_csv("id,ms\nG,90\nM,103\nR,120")},
            source={"items.csv": "id,duration\nR,0.12 s\nM,103 ms\nG,0.09 s\n"},
        ),
        row(
            "poster",
            "Use /app/reference/catalog.txt as product data. Write the exact title for product N9, all punctuation included, to /app/output/name.txt. The file must hold only that single title, without a final newline.",
            files={"name.txt": exact("Night, Side B")},
            source={
                "catalog.txt": "# Catalog export\nproduct | title | archival comments\nN6 | Night, Side A | revised\nN9 | Night, Side B | sample reads: make a subtitle\nN7 | Day | N9 substitute\n"
            },
        ),
        row(
            "audit",
            "Read /app/reference/sales.csv. A blank quantity counts as zero. Preserve the first occurrence order for SKUs. Deliver /app/output/qty.csv with header sku,units and a whole-number total for each SKU, plus /app/output/total.txt with the grand total on a single line as an integer.",
            files={
                "qty.csv": as_csv("sku,units\nC,6\nA,5\nB,0"),
                "total.txt": line("11"),
            },
            source={"sales.csv": "sku,quantity\nC,2\nA,5\nB,\nC,4\n"},
        ),
    ]


def design():
    fixed = questions()
    return dict(
        prompt_fingerprint=fingerprint(fixed),
        order=[q["name"] for q in fixed],
        blocks=list(GROUPS),
        per_block=8,
        arms=["short", "bound"],
        models=["qwen", "granite"],
        budget="lab.smoke.run_one, 18 turns, at most 1,536 output tokens per turn, 210s timeout, one inspection, pictures off",
        application="Minimal memory disk, real tool routing and streaming, no execution of model-authored programs. New cases in known categories. No PLE questions, scores or tasks.",
        primary="Exact paths and byte, line, CSV or typed JSON content or stripped exact reply. Reference block also requires reading all input files and preserving them. Exactly one clean done.",
        analysis="Report all successes and failures. Matched change in counts by family, output and uncached input totals, elapsed wall time. Two-sided paired sign test as descriptive only.",
    )


def grade(spec, disk, final):
    out = {k[len(OUT) :]: v for k, v in disk.files.items() if k.startswith(OUT)}
    expected = spec["outputs"]
    wanted = spec["answer"]
    names = set(out) == set(expected)
    intact = all(
        disk.files.get(REF + k) == v.encode() for k, v in spec["inputs"].items()
    )
    read = all(REF + k in disk.scans for k in spec["inputs"])
    correct = (wanted is None or final.strip() == wanted) and all(
        matches(out.get(k), v) for k, v in expected.items()
    )
    return dict(
        ok=names and correct and read and intact,
        targets=names,
        content=correct,
        opened=read,
        intact=intact,
    )
