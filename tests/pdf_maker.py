"""Small PDFs with ruled tables, for tests. The companies' own filings are theirs, so none are in this repo."""


def _text(x, y, words):
    for a, b in (("\\", r"\\"), ("(", r"\("), (")", r"\)")):
        words = words.replace(a, b)
    return f"BT /F1 7 Tf {x} {y} Td ({words}) Tj ET\n"


def pdf(pages):
    """Each page is what to draw: PDF drawing commands, 600 wide and 800 high."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for drawing in pages:
        kids.append(f"{len(objects) + 1} 0 R")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents {len(objects) + 2} 0 R "
                       "/Resources << /Font << /F1 3 0 R >> >> >>")
        objects.append(f"<< /Length {len(drawing)} >>\nstream\n{drawing}endstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, places = "%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        places.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{place:010} 00000 n \n" for place in places)
    return (f"{out}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n").encode("latin-1")


def words(*lines):
    """A page of text."""
    return "".join(_text(40, 760 - 14 * i, line) for i, line in enumerate(lines))


def picture():
    """A page that is one picture, as a scanner makes."""
    return "q 600 0 0 800 0 0 cm\nBI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI\nQ\n"


def statement(title, groups, dates, rows):
    """A results table: headings and labels in ruled boxes, and all of a column's numbers in one tall box.

    groups: (heading, how many columns). rows: label -> its numbers.
    """
    left, width, top, line = 260, 55, 720, 12
    edges = [40, left, *(left + width * (i + 1) for i in range(len(dates)))]
    bottom = top - 2 * line - line * (len(rows) + 1)
    marks = "0.5 w\n"
    for y in (top, top - 2 * line, bottom):
        marks += f"{edges[0]} {y} m {edges[-1]} {y} l S\n"
    marks += f"{left} {top - line} m {edges[-1]} {top - line} l S\n"
    starts = [0]
    for _, count in groups:
        starts.append(starts[-1] + count)
    for i, x in enumerate(edges):
        begin = top if i < 2 or i - 1 in starts else top - line
        marks += f"{x} {begin} m {x} {bottom} l S\n"
    drawing = words(title) + _text(480, top + 8, "(Rs. in crore)") + marks + _text(44, top - 14, "Particulars")
    for (name, count), start in zip(groups, starts, strict=False):
        middle = left + width * (start + count / 2)
        drawing += _text(middle - 2.3 * len(name), top - 9, name)  # over the middle of its columns
    for i, day in enumerate(dates):
        drawing += _text(left + width * i + 4, top - 21, day)
    for i, (label, numbers) in enumerate(rows.items()):
        y = top - 2 * line - line * (i + 1)
        drawing += _text(44, y, label)
        drawing += "".join(_text(left + width * j + 4, y, number) for j, number in enumerate(numbers))
    return drawing


def grid(title, unit, heading, rows, lefts, top=700):
    """A results table without boxes. heading: its lines, each as (left, words). rows: label -> its numbers."""
    drawing = words(*title) + _text(400, top, unit)
    lines = [*heading, *([(44, label), *zip(lefts, numbers, strict=False)] for label, numbers in rows.items())]
    return drawing + "".join(_text(x, top - 12 * (i + 1), text) for i, line in enumerate(lines) for x, text in line)
