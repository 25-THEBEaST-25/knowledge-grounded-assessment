"""Child process that parses one uploaded PDF or DOCX. Started only by document_sandbox.run().

Reads the document from stdin and writes the result to stdout. `pdf-texts`: a JSON list with the text layer of each page.
`pdf-pages`: each page as a frame (an 8-byte length, then a PNG), empty for a page that cannot be drawn. `docx-parts`: a frame
of JSON (see _Docx), then one frame per picture. It imports nothing from the application."""
import io
import json
import os
import re
import signal
import sys
import threading
import time


class Refused(Exception):
    """The message is shown to the user."""


def _limit_memory(megabytes: int) -> None:
    try:
        import resource
    except ImportError:  # Windows: only the time limit applies
        return
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (megabytes * 2**20, megabytes * 2**20))
        return

    def watch():  # macOS does not enforce RLIMIT_AS; ru_maxrss is in bytes there
        while resource.getrusage(resource.RUSAGE_SELF).ru_maxrss < megabytes * 2**20:
            time.sleep(0.05)
        os._exit(9)
    threading.Thread(target=watch, daemon=True).start()


def _frame(content: bytes) -> bytes:
    return len(content).to_bytes(8, "big") + content


def _pdf_texts(content: bytes) -> bytes:
    from pypdf import PdfReader
    texts = []
    for page in PdfReader(io.BytesIO(content)).pages:
        try:
            texts.append(page.extract_text() or "")
        except MemoryError:
            raise
        except Exception:  # this page's text cannot be read; it can still be read from its picture
            texts.append("")
    return json.dumps(texts).encode()


def _pdf_check(content: bytes, max_pages: int) -> bytes:
    """Refuses a PDF that could never be read, while its sender is still there."""
    import pypdfium2 as pdfium
    try:
        pages = len(pdfium.PdfDocument(content))
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise Refused("This PDF is protected with a password. Save it without one and upload it again.")
        raise
    if not 1 <= pages <= max_pages:
        raise Refused(f"PDF must have between 1 and {max_pages} pages (has {pages}).")
    return b""


def _pdf_pages(content: bytes, scale: float, max_pages: int, max_side: int, max_pixels: int, *only: int) -> bytes:
    """`only`: the numbers of the pages wanted, from 1 (those the file does not have are left out); without them all pages,
    of which there may be `max_pages`."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(content)
    if not only and not 1 <= len(pdf) <= max_pages:
        raise Refused(f"PDF must have between 1 and {max_pages} pages (has {len(pdf)}).")
    pdf.init_forms()  # answers typed into the fields of a form are drawn too
    out, drawn = io.BytesIO(), 0
    for number in [n for n in only if 1 <= n <= len(pdf)] if only else range(1, len(pdf) + 1):
        png = io.BytesIO()
        try:
            page = pdf[number - 1]
            width, height = page.get_size()
            # A page may declare any size, so a PDF of a few bytes could demand gigabytes. The margins cover rounding up.
            fitted = min(scale, 0.99 * max_side / max(width, height, 1), (0.98 * max_pixels / max(width * height, 1)) ** 0.5)
            page.render(scale=fitted).to_pil().save(png, format="PNG")
            drawn += 1
        except (pdfium.PdfiumError, ValueError) as exc:  # one damaged page: the others are still wanted
            sys.stderr.write(f"page {number}: {exc}\n")
            png = io.BytesIO()
        out.write(_frame(png.getvalue()))
    if not drawn and not only:
        raise ValueError("no page could be drawn")
    return out.getvalue()


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_V = "{urn:schemas-microsoft-com:vml}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_INLINE = {_W + name for name in ("ins", "moveTo", "hyperlink", "smartTag", "fldSimple", "sdt", "sdtContent", "customXml", "dir", "bdo")}
_RAISED = dict(zip("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ"))
_DRAWINGS = {_W + name for name in ("drawing", "pict", "object")}
_SHAPES = {"wsp", "chart", "relIds", "contentPart", "shape", "rect", "roundrect", "oval", "line", "polyline", "arc", "curve"}


def _local(element) -> str:
    return element.tag.rpartition("}")[2] if isinstance(element.tag, str) else ""  # comments have no name


class _Docx:
    """Text, tables and pictures of a Word document in the order a reader meets them, as they are seen: without hidden or
    deleted text and comments. The result: {"parts": [{"text": lines} | {"picture": index of its frame} | {"picture": null}],
    "notes": [...]}. `null` is a picture that cannot be read (linked, too large, not a JPEG, PNG or WEBP).
    Notes: HIDDEN_TEXT, DELETED_TEXT, COMMENTS, AUTO_NUMBERS (list numbers are not in the text), PARTS_NOT_READ (equations,
    shapes, charts, symbols, footnotes), STRUCK_TEXT (crossed out: left out), HEADER (a page header or footer with more than a
    name) and TOO_MANY_PICTURES."""

    def __init__(self, content: bytes, max_pictures: int, max_side: int, max_pixels: int, max_bytes: int):
        import docx
        self.document = docx.Document(io.BytesIO(content))
        self.max_pictures, self.max_side, self.max_pixels, self.max_bytes = max_pictures, max_side, max_pixels, max_bytes
        self.notes, self.pictures, self.seen, self.count = set(), [], {}, 0
        styles = self.document.styles.element
        self.styles = {s.get(_W + "styleId"): s for s in styles.iter(_W + "style")}
        self.default_style = next((i for i, s in self.styles.items()
                                   if s.get(_W + "type") == "paragraph" and s.get(_W + "default") in ("1", "true")), None)
        self.defaults = styles.find(f"{_W}docDefaults/{_W}rPrDefault/{_W}rPr")
        self.numbered = self._numbered_lists()

    def read(self) -> bytes:
        parts = []
        for item in self.blocks(self.document.element.body):
            if isinstance(item, dict):
                parts.append(item)
            elif parts and "text" in parts[-1]:
                parts[-1]["text"] += "\n" + item
            else:
                parts.append({"text": item})
        if any(rel.reltype.endswith("/comments") and not rel.is_external and b"<w:comment " in rel.target_part.blob
               for rel in self.document.part.rels.values()):
            self.notes.add("COMMENTS")
        self._note_headers()
        header = json.dumps({"parts": parts, "notes": sorted(self.notes)}).encode()
        return b"".join(map(_frame, [header, *self.pictures]))

    # Every method below returns items: a string is one line, a dict a picture.
    def blocks(self, container) -> list:
        items = []
        for element in container:
            if element.tag == _W + "p":
                items += self.paragraph(element)
            elif element.tag == _W + "tbl":
                items += self.table(element)
            elif element.tag == _W + "altChunk":
                self.notes.add("PARTS_NOT_READ")
            elif element.tag in _INLINE:
                items += self.blocks(element)
            elif element.tag == _MC + "AlternateContent":
                items += self.blocks(self._alternative(element))
            else:
                self._note_unknown(element)
        return items

    def _note_unknown(self, element) -> None:
        """Nothing with words in it is passed over in silence."""
        if any((e.text or "").strip() for e in element.iter() if _local(e) == "t"):
            self.notes.add("PARTS_NOT_READ")

    def _note_headers(self) -> None:
        """Headers and footers usually hold a name, and are not read. One with a question number or many words is reported."""
        for rel in self.document.part.rels.values():
            if rel.reltype.endswith(("/header", "/footer")) and not rel.is_external:
                for p in rel.target_part.element.iter(_W + "p"):
                    text = "".join(t.text or "" for t in p.iter(_W + "t")).strip()
                    if len(text.split()) > 15 or re.match(r"(?i)(?:q(?:ue(?:s(?:tion)?)?)?|ans(?:wer)?)\W*\d", text):
                        self.notes.add("HEADER")

    def table(self, table) -> list:
        """One line per row, its cells separated by tabs. A cell of several lines keeps them, so that a question number at the
        start of a line stays there."""
        items = []
        for row in (r for r in table.iter(_W + "tr") if next(r.iterancestors(_W + "tbl")) is table):
            joinable = False
            for cell in (c for c in row.iter(_W + "tc") if next(c.iterancestors(_W + "tr")) is row):
                lines = [i for i in self.blocks(cell) if isinstance(i, dict) or i.strip()]
                if joinable and lines and isinstance(lines[0], str):
                    items[-1] += "\t" + lines.pop(0)
                    joinable = not lines
                elif lines:
                    joinable = len(lines) == 1 and isinstance(lines[0], str)
                items += lines
        return items

    def paragraph(self, p) -> list:
        self._note_number(p)
        style = p.find(f"{_W}pPr/{_W}pStyle")
        out = _Lines()
        self.inline(p, style.get(_W + "val") if style is not None else self.default_style, out)
        return out.items() + out.after

    def inline(self, container, style, out) -> None:
        for element in container:
            name = _local(element)
            if element.tag == _W + "r":
                self.run(element, style, out)
            elif element.tag in _INLINE:
                self.inline(element, style, out)
            elif element.tag in (_W + "del", _W + "moveFrom"):
                if any(e.text for e in element.iter(_W + "delText", _W + "t")):
                    self.notes.add("DELETED_TEXT")
            elif element.tag == _MC + "AlternateContent":
                self.inline(self._alternative(element), style, out)
            elif name in ("oMath", "oMathPara"):
                self.notes.add("PARTS_NOT_READ")
            else:
                self._note_unknown(element)

    def run(self, r, style, out) -> None:
        if self._invisible(r, style):
            if any((e.text or "").strip() for e in r.iter(_W + "t")) or any(True for _ in r.iter(*_DRAWINGS)):
                self.notes.add("HIDDEN_TEXT")
            return
        if any(self._on(self._property(r, style, name)) for name in ("strike", "dstrike")):
            if any((e.text or "").strip() for e in r.iter(_W + "t")):
                self.notes.add("STRUCK_TEXT")
            return
        raised = self._property(r, style, "vertAlign")
        if raised is not None and raised.get(_W + "val") == "superscript":
            text = "".join(e.text or "" for e in r.iter(_W + "t"))
            if text.strip() and all(c in _RAISED for c in text):  # 10 to the power of 8 is not 108
                out.text += "".join(_RAISED[c] for c in text)
                return
        self.run_content(r, out)

    def run_content(self, container, out) -> None:
        for element in container:
            name = _local(element)
            if element.tag == _W + "t":
                out.text += element.text or ""
            elif element.tag == _W + "tab":
                out.text += "\t"
            elif element.tag in (_W + "br", _W + "cr"):
                out.text += "\n"
            elif element.tag == _W + "noBreakHyphen":
                out.text += "-"
            elif element.tag == _W + "delText":
                self.notes.add("DELETED_TEXT")
            elif element.tag == _W + "sym":
                out.text += "\ufffd"
                self.notes.add("PARTS_NOT_READ")
            elif name in ("footnoteReference", "endnoteReference"):
                self.notes.add("PARTS_NOT_READ")
            elif element.tag == _MC + "AlternateContent":
                self.run_content(self._alternative(element), out)
            elif element.tag in _DRAWINGS:
                self.graphic(element, out)
            else:
                self._note_unknown(element)

    @staticmethod
    def _on(switch) -> bool:
        return switch is not None and switch.get(_W + "val", "1") not in ("0", "false", "off")

    @staticmethod
    def _alternative(element):
        """What Word shows of a choice between formats. Ink has its picture only in the fallback."""
        choice, fallback = element.find(_MC + "Choice"), element.find(_MC + "Fallback")
        if choice is None or (fallback is not None and any(_local(e) == "contentPart" for e in choice.iter())):
            return fallback if fallback is not None else ()
        return choice

    def graphic(self, container, out) -> None:
        for element in container:
            name = _local(element)
            if name == "docPr" and element.get("hidden") in ("1", "true"):
                self.notes.add("HIDDEN_TEXT")
                return
            if element.tag == _W + "txbxContent":
                out.after += self.blocks(element)
            elif element.tag == _MC + "AlternateContent":
                self.graphic(self._alternative(element), out)
            elif name == "pic":
                self.picture(out, element)
            elif element.tag == _V + "imagedata":
                cropped = any(key.startswith("crop") for key in element.keys())
                self.add_picture(out, None if cropped else element.get(_R + "id"))
            else:
                if name in _SHAPES and not any(True for _ in element.iter(_W + "txbxContent", _V + "imagedata")):
                    self.notes.add("PARTS_NOT_READ")
                self.graphic(element, out)

    def picture(self, out, pic) -> None:
        blip = next(pic.iter(_A + "blip"), None)
        rect, frame = next(pic.iter(_A + "srcRect"), None), next(pic.iter(_A + "xfrm"), None)
        crop = tuple(min(1.0, max(0.0, int(rect.get(side, "0")) / 100_000)) for side in "ltrb") if rect is not None else (0.0,) * 4
        turn = int(frame.get("rot", "0")) / 60_000 % 360 if frame is not None else 0
        self.add_picture(out, blip.get(_R + "embed") if blip is not None else None, crop, turn)

    def add_picture(self, out, rel_id, crop=(0.0,) * 4, turn=0.0) -> None:
        self.count += 1
        if self.count > self.max_pictures:
            self.notes.add("TOO_MANY_PICTURES")
            return
        key = (rel_id, crop, turn)
        if key not in self.seen:
            content = self._picture_bytes(rel_id, crop, turn)
            if content is None or sum(map(len, self.pictures)) + len(content) > self.max_bytes:
                self.seen[key] = None
            else:
                self.seen[key] = len(self.pictures)
                self.pictures.append(content)
        out.picture(self.seen[key])

    def _picture_bytes(self, rel_id, crop, turn):
        """The picture as Word shows it, or None. The size is checked before anything is decoded."""
        from PIL import Image, ImageOps
        rel = self.document.part.rels.get(rel_id)
        if rel is None or rel.is_external:  # a linked picture is never fetched
            return None
        blob = rel.target_part.blob
        try:
            with Image.open(io.BytesIO(blob), formats=("JPEG", "PNG", "WEBP")) as img:
                width, height = img.size
                if max(width, height) > self.max_side or width * height > self.max_pixels:
                    return None
                if not any(crop) and not turn:
                    return blob  # unchanged: OCR applies the EXIF orientation, as for any other photo
                if not turn:
                    img = ImageOps.exif_transpose(img)
                left, top, right, bottom = crop
                box = (round(img.width * left), round(img.height * top), round(img.width * (1 - right)), round(img.height * (1 - bottom)))
                if box[0] >= box[2] or box[1] >= box[3]:
                    return None
                shown = img.convert("RGB").crop(box).rotate(-turn, expand=True, fillcolor="white")
                if max(shown.size) > self.max_side or shown.width * shown.height > self.max_pixels:
                    return None
                png = io.BytesIO()
                shown.save(png, format="PNG")
                return png.getvalue()
        except MemoryError:
            raise
        except Exception:  # Pillow raises many types for damaged pictures
            return None

    def _property(self, r, style, name):
        """A run property as Word finds it: on the run, its character style, the paragraph style, the defaults."""
        rpr = r.find(_W + "rPr")
        if rpr is not None and rpr.find(_W + name) is not None:
            return rpr.find(_W + name)
        char_style = rpr.find(_W + "rStyle") if rpr is not None else None
        for style_id in (char_style.get(_W + "val") if char_style is not None else None, style):
            for s in self._chain(style_id):
                found = s.find(f"{_W}rPr/{_W}{name}")
                if found is not None:
                    return found
        return self.defaults.find(_W + name) if self.defaults is not None else None

    def _chain(self, style_id):
        visited = set()
        while style_id in self.styles and style_id not in visited:
            visited.add(style_id)
            yield self.styles[style_id]
            based = self.styles[style_id].find(_W + "basedOn")
            style_id = based.get(_W + "val") if based is not None else None

    def _invisible(self, r, style) -> bool:
        vanish, colour, size = (self._property(r, style, name) for name in ("vanish", "color", "sz"))
        if self._on(vanish):
            return True
        if size is not None and (size.get(_W + "val") or "").isdigit() and int(size.get(_W + "val")) <= 4:  # 2 points
            return True
        value = (colour.get(_W + "val") or "") if colour is not None else ""
        almost_white = bool(re.fullmatch(r"[0-9A-Fa-f]{6}", value)) and min(bytes.fromhex(value)) >= 0xE8
        return almost_white and not self._on_colour(r)

    @staticmethod
    def _on_colour(r) -> bool:
        """White text on a coloured background can be read."""
        for holder in [r, *r.iterancestors(_W + "p", _W + "tc", _W + "tbl")]:
            properties = holder.find(f"{holder.tag}Pr")
            for mark in (properties if properties is not None else ()):
                if mark.tag == _W + "highlight" or (mark.tag == _W + "shd"
                                                    and (mark.get(_W + "fill") or "auto").upper() not in ("AUTO", "FFFFFF")):
                    return True
        return False

    def _numbered_lists(self) -> set:
        """(numId, level) of the lists whose items have numbers or letters rather than bullets."""
        part = next((rel.target_part for rel in self.document.part.rels.values()
                     if rel.reltype.endswith("/numbering") and not rel.is_external), None)
        if part is None:
            return set()
        numbering = part.element
        levels = {(a.get(_W + "abstractNumId"), lvl.get(_W + "ilvl")): self._shows_number(lvl)
                  for a in numbering.iter(_W + "abstractNum") for lvl in a.iter(_W + "lvl")}
        linked = {a.get(_W + "abstractNumId") for a in numbering.iter(_W + "abstractNum") if a.find(_W + "numStyleLink") is not None}
        out = set()
        for num in numbering.findall(_W + "num"):
            abstract, own = num.find(_W + "abstractNumId"), num.get(_W + "numId")
            if abstract is None:
                continue
            shown = {level: shows for (number, level), shows in levels.items() if number == abstract.get(_W + "val")}
            if abstract.get(_W + "val") in linked:  # its levels are kept with a style: assume numbers
                shown = dict.fromkeys(map(str, range(9)), True)
            shown.update({lvl.get(_W + "ilvl"): self._shows_number(lvl) for lvl in num.iter(_W + "lvl")})
            out |= {(own, level) for level, shows in shown.items() if shows}
        return out

    @staticmethod
    def _shows_number(level) -> bool:
        kind, words = level.find(_W + "numFmt"), level.find(_W + "lvlText")
        kind = kind.get(_W + "val") if kind is not None else "decimal"  # what Word uses if none is given
        return kind not in ("bullet", "none") or (kind == "none" and words is not None
                                                  and any(c.isalnum() for c in words.get(_W + "val") or ""))

    def _note_number(self, p) -> None:
        style = p.find(f"{_W}pPr/{_W}pStyle")
        own = p.find(f"{_W}pPr/{_W}numPr")
        for number in [own] if own is not None else [
                s.find(f"{_W}pPr/{_W}numPr") for s in self._chain(style.get(_W + "val") if style is not None else None)]:
            if number is not None and number.find(_W + "numId") is not None:
                level = number.find(_W + "ilvl")
                if (number.find(_W + "numId").get(_W + "val"), level.get(_W + "val") if level is not None else "0") in self.numbered:
                    self.notes.add("AUTO_NUMBERS")
                return


class _Lines:
    """The lines and pictures of one paragraph; `after` holds what stands in its text boxes."""

    def __init__(self):
        self.text, self.done, self.after = "", [], []

    def picture(self, index) -> None:
        if self.text.strip():
            self.done += self.text.splitlines()
        self.text = ""
        self.done.append({"picture": index})

    def items(self) -> list:
        return self.done + (self.text.splitlines() if self.text or self.done else [""])


def _docx_parts(content: bytes, max_pictures: int, max_side: int, max_pixels: int, max_bytes: int) -> bytes:
    return _Docx(content, max_pictures, max_side, max_pixels, max_bytes).read()


if __name__ == "__main__":
    _limit_memory(int(sys.argv[1]))
    if hasattr(signal, "alarm"):
        signal.alarm(int(sys.argv[2]))  # the parent enforces the time limit too, but may be stopped first
    operation, args = sys.argv[3], [float(a) if "." in a else int(a) for a in sys.argv[4:]]
    try:
        result = {"pdf-texts": _pdf_texts, "docx-parts": _docx_parts, "pdf-pages": _pdf_pages, "pdf-check": _pdf_check}[operation](sys.stdin.buffer.read(), *args)
    except Refused as exc:
        sys.stderr.write(str(exc))
        sys.exit(3)
    except MemoryError:
        sys.exit(9)
    sys.stdout.buffer.write(result)
