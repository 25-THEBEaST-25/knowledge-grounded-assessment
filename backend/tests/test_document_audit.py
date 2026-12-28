"""What a sheet holds and nobody was told about before the audit of December 2026. Generated files and a scripted OCR; nothing
here says how well real handwriting is read."""
import io

import numpy as np
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from PIL import Image, ImageDraw, ImageFilter
from pypdf import PdfReader, PdfWriter

from backend.app.services import docx_utils, page_quality, pdf_utils
from backend.app.services.answer_mapping import AnswerSheetMapper
from backend.app.services.ocr_service import OCRLine, build_result, decode_image
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401
from backend.tests.sheet_files import encoded, pdf_of, picture, word
from backend.tests.test_assessment_access import world  # noqa: F401
from backend.tests.test_multimodal_answers import A, B, send


# ---------- PDF forms ----------
def form_pdf(value: str) -> bytes:
    """One page with a text field."""
    objects = ["<</Type/Catalog/Pages 2 0 R/AcroForm<</Fields[5 0 R]/DR<</Font<</F1 4 0 R>>>>/DA(/F1 14 Tf 0 g)>>>>",
               "<</Type/Pages/Kids[3 0 R]/Count 1>>",
               "<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Resources<</Font<</F1 4 0 R>>>>/Annots[5 0 R]>>",
               "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
               f"<</Type/Annot/Subtype/Widget/FT/Tx/T(a)/V({value})/Rect[50 600 550 640]/F 4/DA(/F1 14 Tf 0 g)>>"]
    out, offsets = "%PDF-1.4\n", []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    return f"{out}xref\n0 6\n0000000000 65535 f \n{table}trailer<</Size 6/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF".encode()


def test_an_answer_typed_into_a_pdf_form_is_drawn():
    def ink(value):
        page, = pdf_utils.render_pdf_pages(form_pdf(value))
        return int((decode_image(page).min(axis=2) < 128).sum())
    assert ink("the student typed physical data link network") > ink("") + 500


# ---------- files that can never be read are refused while the student is there ----------
def locked_pdf() -> bytes:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_of(picture(A)))))
    writer.encrypt("secret")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize("name, make, message", [
    ("s.pdf", locked_pdf, "password"),
    ("s.pdf", lambda: pdf_of(*[Image.new("1", (20, 20), 1)] * 31), "between 1 and 30 pages"),
    ("s.png", lambda: encoded(Image.new("1", (8001, 10), 1)), "exceeds maximum limit"),
    ("s.png", lambda: encoded(Image.new("1", (6000, 6000), 1)), "maximum limit"),
    ("s.jpg", lambda: b"\xff\xd8\xff\xe0 not a photo", "not a valid image"),
])
def test_a_file_that_can_never_be_read_is_refused_at_the_upload(world, name, make, message):
    r = send(world, name, make(), roll="R080")
    assert r.status_code == 422 and message in r.json()["detail"]
    assert "R080" not in str(world["alice"].get(f"/assessments/{world['X']['id']}/dashboard").json())


def test_a_pdf_that_only_forbids_printing_is_accepted(world):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_of(picture(A)))))
    writer.encrypt(user_password="", owner_password="owner")
    out = io.BytesIO()
    writer.write(out)
    assert send(world, "s.pdf", out.getvalue()).status_code == 201


# ---------- pictures ----------
@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
def test_black_writing_on_a_transparent_picture_stays_readable(mode):
    img = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((20, 20, 60, 60), fill=(0, 0, 0, 255))
    if mode == "P":
        img = img.quantize(4)
    pixels = decode_image(encoded(img.convert(mode)))
    assert tuple(pixels[40, 40]) == (0, 0, 0) and tuple(pixels[80, 150]) == (255, 255, 255)


LINES = ["Q1. first line of the answer"] + [f"line {i} of the answer, with many words" for i in range(1, 15)]


def boxes(count):
    return [(80, 90 + 60 * i, 640, 125 + 60 * i) for i in range(count)]


def unread(img: Image.Image, read: int) -> bool:
    return page_quality.has_unread_ink(np.asarray(img.convert("RGB")), boxes(read), img.size)


def ruled(img: Image.Image, tilt=0) -> Image.Image:
    lines = Image.new("L", img.size, 255)
    draw = ImageDraw.Draw(lines)
    for y in range(-200, img.height + 200, 60):
        draw.line((0, y + 40, img.width, y + 40 + tilt), fill=120, width=2)
    draw.line((60, 0, 60, img.height), fill=120, width=2)
    return Image.composite(img, Image.merge("RGB", [lines] * 3), lines.point(lambda v: 255 if v == 255 else 0))


def shaded(img: Image.Image) -> Image.Image:
    shade = np.linspace(1, 0.55, img.width)[None, :, None]
    return Image.fromarray((np.asarray(img) * shade).astype(np.uint8))


@pytest.mark.parametrize("change", [lambda i: i, ruled, lambda i: ruled(i, tilt=15), shaded, lambda i: i.filter(ImageFilter.GaussianBlur(1))])
def test_lines_that_ocr_passed_over_are_noticed_and_paper_is_not(change):
    img = change(picture(*LINES))
    assert not unread(img, 15), "everything was read"
    assert not unread(img, 14), "one short line more is not worth a warning on every sheet"
    assert unread(img, 5) and unread(img, 1)


def test_a_drawing_beside_the_text_is_noticed():
    img = picture(*LINES[:3])
    draw = ImageDraw.Draw(img)
    for i in range(6):
        draw.ellipse((150 + 90 * i, 600, 210 + 90 * i, 660), outline="black", width=4)
        draw.line((180 + 90 * i, 700, 220 + 90 * i, 760), fill="black", width=4)
    assert unread(img, 3)


def test_an_empty_page_and_a_page_without_boxes_are_other_problems():
    assert not unread(picture(), 1) and not unread(picture(*LINES), 0)


def test_one_line_that_was_hardly_read_is_not_hidden_by_the_others():
    def flags(conf):
        rows = [OCRLine("Q1. alpha", 0.97, [0, 0, 300, 30])] + [OCRLine(f"good {i}", 0.96, [0, 40 * i, 300, 40 * i + 30]) for i in range(1, 8)]
        mapper = AnswerSheetMapper(["Q1", "Q2"])
        mapper.add_page(1, build_result([*rows, OCRLine("xq1 7z nt", conf, [0, 400, 300, 430]), OCRLine("Q2. beta", 0.97, [0, 440, 300, 470])], "f"))
        return {key: a.flags for key, a in mapper.answers().items()}
    assert flags(0.25) == {"Q1": ["LINE_HARD_TO_READ"], "Q2": []} and flags(0.9) == {"Q1": [], "Q2": []}


# ---------- Word ----------
def doc(edit, *content):
    read = docx_utils.read(word(*(content or (A, B)), edit=edit))
    return "\n".join(p.text for p in read.parts), read.notes


def run(document, text="x", **font):
    r = document.add_paragraph("before ").add_run(text)
    for name, value in font.items():
        setattr(r.font, name, value)
    return r


@pytest.mark.parametrize("header, noted", [("Asha  Roll 12", False), ("Page 3", False), ("Q2. My whole second answer", True),
                                           (" ".join(["word"] * 16), True)])
@pytest.mark.parametrize("place", ["header", "footer"])
def test_a_page_header_with_more_than_a_name_is_reported(header, noted, place):
    def edit(document):
        getattr(document.sections[0], place).paragraphs[0].text = header
    text, notes = doc(edit)
    assert header not in text and notes == (["HEADER"] if noted else [])


def test_a_power_is_not_a_longer_number():
    def edit(document):
        p = document.add_paragraph("it is 10")
        p.add_run("8").font.superscript = True
        p.add_run(" and x")
        p.add_run("n+1").font.superscript = True
        p.add_run(" and H")
        p.add_run("2").font.subscript = True
        p.add_run("O and 1")
        p.add_run("st").font.superscript = True
    text, notes = doc(edit)
    assert text.endswith("it is 10⁸ and xⁿ⁺¹ and H2O and 1st") and notes == []


@pytest.mark.parametrize("font", ["strike", "double_strike"])
def test_crossed_out_text_is_left_out_and_reported(font):
    text, notes = doc(lambda d: run(d, "crossed out", **{font: True}))
    assert "crossed out" not in text and notes == ["STRUCK_TEXT"]


@pytest.mark.parametrize("colour, hidden", [("FFFFFF", True), ("FEFEFE", True), ("F2F2F2", True), ("FFFF00", False), ("808080", False)])
def test_text_in_the_colour_of_the_paper_is_hidden(colour, hidden):
    from docx.shared import RGBColor
    text, notes = doc(lambda d: setattr(run(d, "pale").font.color, "rgb", RGBColor.from_string(colour)))
    assert ("pale" not in text, notes) == (hidden, ["HIDDEN_TEXT"] if hidden else [])


MATH = ('<m:oMathPara xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:oMath><m:r><m:t>E=mc</m:t></m:r></m:oMath>'
        '</m:oMathPara>')
RUBY = f"<w:r {nsdecls('w')}><w:ruby><w:rt><w:r><w:t>kan</w:t></w:r></w:rt><w:rubyBase><w:r><w:t>base</w:t></w:r></w:rubyBase></w:ruby></w:r>"


@pytest.mark.parametrize("add", [lambda d: d.element.body.insert(0, parse_xml(MATH)),
                                 lambda d: d.add_paragraph()._p.append(parse_xml(RUBY))], ids=["equation", "ruby"])
def test_words_in_a_place_that_is_not_read_are_reported(add):
    assert doc(add)[1] == ["PARTS_NOT_READ"]


def numbered(level: str, extra="") -> bytes:
    """A document with one list whose only level is `level`."""
    def edit(document):
        p = document.add_paragraph("item")
        ppr = p._p.get_or_add_pPr()
        ppr.append(parse_xml(f'<w:numPr {nsdecls("w")}><w:ilvl w:val="0"/><w:numId w:val="901"/></w:numPr>'))
        root = document.part.numbering_part.element
        root.insert(0, parse_xml(f'<w:abstractNum {nsdecls("w")} w:abstractNumId="901">{level}</w:abstractNum>'))
        root.append(parse_xml(f'<w:num {nsdecls("w")} w:numId="901"><w:abstractNumId w:val="901"/>{extra}</w:num>'))
        assert root.find(qn("w:num")) is not None
    return word(A, B, edit=edit)


BULLET = '<w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="-"/></w:lvl>'


@pytest.mark.parametrize("level, extra, noted", [
    (BULLET, "", False),
    ('<w:lvl w:ilvl="0"><w:numFmt w:val="none"/><w:lvlText w:val=""/></w:lvl>', "", False),
    ('<w:lvl w:ilvl="0"><w:lvlText w:val="%1."/></w:lvl>', "", True),
    ('<w:lvl w:ilvl="0"><w:numFmt w:val="none"/><w:lvlText w:val="Q2."/></w:lvl>', "", True),
    (BULLET, '<w:lvlOverride w:ilvl="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl></w:lvlOverride>', True),
    ('<w:numStyleLink w:val="Some"/>', "", True)])
def test_every_kind_of_automatic_number_is_reported(level, extra, noted):
    assert docx_utils.read(numbered(level, extra)).notes == (["AUTO_NUMBERS"] if noted else [])


def test_an_ordinary_document_has_no_notes():
    assert docx_utils.read(word(A, [["x", "y"]], B)).notes == []
