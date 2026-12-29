"""Answer sheets made at test time: pictures drawn with Pillow, Word documents with python-docx, small PDFs."""
import io
import re
import zipfile

import docx
import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFont

FONT = ImageFont.load_default(size=26)


def picture(*lines, size=(1000, 1400), ink="black", paper="white") -> Image.Image:
    """A page with these lines written on it."""
    img = Image.new("RGB", size, paper)
    for i, line in enumerate(lines):
        ImageDraw.Draw(img).text((80, 90 + 60 * i), line, fill=ink, font=FONT)
    return img


def encoded(img: Image.Image, fmt="PNG", **options) -> bytes:
    out = io.BytesIO()
    img.save(out, format=fmt, **options)
    return out.getvalue()


def pdf_of(*pages: Image.Image) -> bytes:
    """A scanned PDF: pictures only."""
    return encoded(pages[0], "PDF", save_all=True, append_images=list(pages[1:]), resolution=100)


def typed_pdf(*pages: str, hidden=()) -> bytes:
    """A PDF with one text line per page ("" for a page without a text layer); `hidden`: numbers of pages whose text is there
    but not drawn."""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objects = ["<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Kids[{kids}]/Count {len(pages)}>>",
               "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    for i, text in enumerate(pages):
        shown = text.replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf {3 if i + 1 in hidden else 0} Tr 50 700 Td ({shown}) Tj ET" if text else ""
        objects += [f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Resources<</Font<</F1 3 0 R>>>>/Contents {5 + 2 * i} 0 R>>",
                    f"<</Length {len(stream)}>>stream\n{stream}\nendstream"]
    out, offsets = "%PDF-1.4\n", []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    return (f"{out}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
            f"trailer<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF").encode()


def joined_pdf(*parts: bytes) -> bytes:
    out = pdfium.PdfDocument.new()
    for part in parts:
        out.import_pages(pdfium.PdfDocument(part))
    buffer = io.BytesIO()
    out.save(buffer)
    return buffer.getvalue()


def word(*content, edit=None) -> bytes:
    """A DOCX: a string is a paragraph, bytes a picture, a list of rows a table. `edit` changes the document before saving."""
    document = docx.Document()
    for item in content:
        if isinstance(item, str):
            document.add_paragraph(item)
        elif isinstance(item, bytes):
            document.add_picture(io.BytesIO(item))
        else:
            table = document.add_table(rows=0, cols=len(item[0]))
            for row in item:
                for cell, text in zip(table.add_row().cells, row):
                    cell.text = text
    if edit:
        edit(document)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def with_xml(content: bytes, find: str, replace: str, part="word/document.xml") -> bytes:
    """The DOCX with one piece of its XML changed, for what python-docx cannot write."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(content)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == part:
                text, changed = re.subn(find, lambda _m: replace, data.decode(), count=1)
                assert changed, f"{find!r} is not in {name}"
                data = text.encode()
            dst.writestr(name, data)
    return out.getvalue()
