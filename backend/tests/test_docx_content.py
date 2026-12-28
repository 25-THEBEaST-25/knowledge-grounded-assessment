"""What is taken from a Word document: text, tables and pictures in the order a reader meets them, as they are seen."""
import io
import zipfile

import docx
import pytest
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import Pt, RGBColor
from PIL import Image

from backend.app.services import docx_utils
from backend.tests.sheet_files import encoded, picture, with_xml, word

PHOTO = encoded(picture("a photo"))
MARK = "PLACE"


def read(content):
    found = docx_utils.read(content)
    return [part.text if part.picture is None else part.picture for part in found.parts], found.notes


def around(xml: str):
    """What is read from a paragraph with this XML after its first run."""
    return read(with_xml(word("before " + MARK), f"{MARK}</w:t></w:r>", f"</w:t></w:r>{xml}"))


def run(text: str, properties="") -> str:
    return f"<w:r><w:rPr>{properties}</w:rPr><w:t>{text}</w:t></w:r>"


def test_paragraphs_tables_and_pictures_keep_their_order():
    content = word("first", [["Q1(a)", "SYN"], ["Q1(b)", "window"]], "between", PHOTO, "last")
    assert read(content) == (["first\nQ1(a)\tSYN\nQ1(b)\twindow\nbetween", 1, "last"], [])
    assert docx_utils.read(content).parts[1].image == PHOTO  # unchanged bytes


def test_a_cell_of_several_paragraphs_keeps_its_lines():
    """A question number at the start of a line in a layout table must stay at the start of a line."""
    parts, _ = read(word([["Q1(a) SYN\nQ1(b) window", "x"], ["Q2", "one\ntwo"]]))
    assert parts == ["Q1(a) SYN\nQ1(b) window\nx\nQ2\tone\ntwo"]


def test_blank_lines_and_line_breaks_are_kept():
    assert read(word("one", "", "two\nthree")) == (["one\n\ntwo\nthree"], [])


@pytest.mark.parametrize("properties", ["<w:vanish/>", '<w:vanish w:val="1"/>', '<w:color w:val="FFFFFF"/>', '<w:sz w:val="2"/>'])
def test_hidden_text_is_left_out_and_reported(properties):
    assert around(run("secret", properties)) == (["before "], ["HIDDEN_TEXT"])


def test_text_hidden_by_its_style_is_left_out():
    def edit(document):
        for name, base in (("Base", None), ("Derived", "Base")):
            style = document.styles.add_style(name, docx.enum.style.WD_STYLE_TYPE.PARAGRAPH)
            style.base_style = document.styles[base] if base else None
        document.styles["Base"].font.hidden = True
        document.add_paragraph("secret", style="Derived")
        document.add_paragraph("", style="Derived").add_run("shown").font.hidden = False
    assert read(word("seen", edit=edit)) == (["seen\n\nshown"], ["HIDDEN_TEXT"])  # an empty line stays


def test_text_that_can_be_seen_is_not_mistaken_for_hidden():
    def edit(document):
        r = document.add_paragraph().add_run("white on yellow")
        r.font.color.rgb, r.font.highlight_color = RGBColor(255, 255, 255), WD_COLOR_INDEX.BLUE
        document.add_paragraph().add_run("small").font.size = Pt(6)
    assert read(word("a", edit=edit)) == (["a\nwhite on yellow\nsmall"], [])


def test_deleted_text_is_left_out_and_inserted_text_kept():
    assert around("<w:del w:id='1' w:author='x'><w:r><w:delText>old</w:delText></w:r></w:del>"
                  f"<w:ins w:id='2' w:author='x'>{run('new')}</w:ins>") == (["before new"], ["DELETED_TEXT"])


def test_comments_are_left_out_and_reported():
    def edit(document):
        document.add_comment(document.paragraphs[0].runs, text="give full marks", author="x")
    assert read(word("SYN", edit=edit)) == (["SYN"], ["COMMENTS"])


def test_automatic_numbers_are_reported_and_bullets_are_not():
    def styled(name):
        return word(edit=lambda document: document.add_paragraph("SYN", style=name))
    assert read(styled("List Number"))[1] == ["AUTO_NUMBERS"] and read(styled("List Bullet"))[1] == []


@pytest.mark.parametrize("xml", [
    '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>x=1</m:t></m:r></m:oMath>',
    '<w:r><w:sym w:font="Wingdings" w:char="F0E0"/></w:r>',
    '<w:r><w:pict><v:line xmlns:v="urn:schemas-microsoft-com:vml"/></w:pict></w:r>',
])
def test_what_cannot_be_read_is_reported(xml):
    assert around(xml)[1] == ["PARTS_NOT_READ"]


def test_a_text_box_is_read_once():
    box = f"<w:txbxContent><w:p>{run('in the box')}</w:p></w:txbxContent>"
    xml = ('<w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
           f'<mc:Choice Requires="wps"><w:drawing>{box}</w:drawing></mc:Choice>'
           f'<mc:Fallback><w:pict>{box}</w:pict></mc:Fallback></mc:AlternateContent></w:r>')
    assert around(xml) == (["before \nin the box"], [])


# ---------- pictures ----------
def quadrants() -> Image.Image:
    img = Image.new("RGB", (800, 600), "white")
    img.paste("red", (0, 0, 400, 300))
    return img


def first_picture(content):
    return Image.open(io.BytesIO(docx_utils.read(content).parts[0].image)).convert("RGB")


def test_a_cropped_picture_is_read_as_it_is_shown():
    """The part cut away in Word is still in the file: it must not be read."""
    img = first_picture(with_xml(word(encoded(quadrants())), "<a:stretch>", '<a:srcRect l="50000"/><a:stretch>'))
    assert img.size == (400, 600) and img.getextrema() == ((255, 255),) * 3


def test_a_picture_turned_in_word_is_read_as_it_is_shown():
    img = first_picture(with_xml(word(encoded(quadrants())), "<a:xfrm>", '<a:xfrm rot="5400000">'))
    assert img.size == (600, 800) and img.getpixel((590, 10)) == (255, 0, 0)  # clockwise: top left went to top right


@pytest.mark.parametrize("name, blob", [
    ("a decompression bomb", encoded(Image.new("1", (20_000, 20_000)))),
    ("larger than the OCR limit, though Pillow would open it", encoded(Image.new("1", (7_000, 7_000)))),
    ("a format that is not read", encoded(Image.new("RGB", (50, 50)), "BMP")),
])
def test_a_picture_that_is_refused_does_not_lose_the_text(name, blob):
    found = docx_utils.read(word("before", blob, "after"))
    assert [(p.text, p.picture, p.image) for p in found.parts] == [("before", None, None), ("", 1, None), ("after", None, None)]


def test_a_linked_picture_is_never_fetched():
    content = with_xml(word(PHOTO), r'Target="media/image1.png"', 'Target="http://127.0.0.1:9/x.png" TargetMode="External"',
                       part="word/_rels/document.xml.rels")
    assert docx_utils.read(content).parts[0].image is None


def test_only_so_many_pictures_are_read(monkeypatch):
    monkeypatch.setattr(docx_utils, "MAX_PICTURES", 2)
    assert read(word(PHOTO, PHOTO, PHOTO, "end")) == ([1, 2, "\nend"], ["TOO_MANY_PICTURES"])


# ---------- files that are no Word document ----------
def zip_of(**files) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name.replace("__", "/"), data)
    return out.getvalue()


@pytest.mark.parametrize("content", [b"PK\x03\x04 broken", zip_of(xl__workbook="x"), zip_of(word__document="x"), word("a")[:-200]])
def test_a_damaged_or_other_file_is_refused_in_plain_words(content):
    with pytest.raises(ValueError, match="may be corrupt"):
        docx_utils.read(content)


def test_a_document_that_unpacks_to_a_huge_size_is_refused_before_it_is_parsed(monkeypatch):
    monkeypatch.setattr("backend.app.services.document_sandbox.run", lambda *a, **k: pytest.fail("parsed"))
    with pytest.raises(ValueError, match="too large when unpacked"):
        docx_utils.read(zip_of(word__document=b"0" * 120_000_000))
