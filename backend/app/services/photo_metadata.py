"""Takes out of an uploaded file what a camera wrote about the person: place, time, device, owner.

The picture itself is not touched: its compressed data is copied byte for byte, never decoded and encoded again. Of the
metadata only what is needed to show it correctly stays: the rotation, the colour profile and the resolution.

JPEG, PNG and WebP are taken apart into their blocks and put together again from a list of allowed ones, so an unknown kind
of block is left out. Pictures inside a Word file are treated the same way. Inside a PDF the metadata of photos is
overwritten with zeros in place, because a PDF records the position of everything in it.

Not covered: the document properties of a PDF or Word file (its author, for example), and a photo that a PDF program
compressed a second time. docs/security.md says so."""
import io
import logging
import re
import struct
import zipfile
import zlib
from typing import Optional

from PIL import Image

logger = logging.getLogger(__name__)
_ORIENTATION = 0x0112
_EXIF = b"Exif\x00\x00"
# This runs in the server's own process, on files anyone may have made. A photo has a few hundred blocks, a large PNG some
# thousands; a file of millions of empty ones would take gigabytes.
MAX_BLOCKS = 100_000
MAX_UNPACKED_BYTES = 100 * 1024 * 1024  # of a Word file, as in docx_utils


class _Unreadable(ValueError):
    pass


class _Blocks:
    """Counts the blocks of one upload, over all pictures in it."""

    def __init__(self) -> None:
        self.left = MAX_BLOCKS

    def next(self) -> None:
        self.left -= 1
        if self.left < 0:
            raise _Unreadable("too many blocks")

    def orientation(self, exif: bytes) -> Optional[bytes]:
        self.left -= 100  # reading EXIF is slow, and a file could repeat it
        self.next()
        return _orientation(exif)


def _orientation(exif: bytes) -> Optional[bytes]:
    """A new EXIF block with nothing but the rotation, or None if the picture is upright or its EXIF is damaged."""
    try:
        found = Image.Exif()
        found.load(exif if exif.startswith(_EXIF) else _EXIF + exif)
        value = found.get(_ORIENTATION)
        if not isinstance(value, int) or not 2 <= value <= 8:
            return None
        new = Image.Exif()
        new[_ORIENTATION] = value
        return _EXIF + new.tobytes().removeprefix(_EXIF)
    except Exception:  # damaged EXIF: Pillow raises many kinds; ocr_service then reads the picture as stored, too
        return None


# ---------- JPEG ----------
def _jpeg_allowed(marker: int, body: bytes) -> bool:
    if marker == 0xE0:
        return body.startswith(b"JFIF\x00")
    if marker == 0xE2:
        return body.startswith(b"ICC_PROFILE\x00")
    if marker == 0xEE:
        return body.startswith(b"Adobe")  # says how the colours are stored
    return not (0xE0 <= marker <= 0xEF or marker == 0xFE)  # other application blocks and comments


_NEXT_MARKER = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")  # not a stuffed byte, a restart or padding


def _jpeg(data: bytes, blocks: _Blocks) -> bytes:
    out, at, rotation, size = [b"\xff\xd8"], 2, None, len(data)
    while True:
        blocks.next()
        while at < size and data[at] == 0xFF and at + 1 < size and data[at + 1] == 0xFF:
            at += 1  # padding before a marker
        if at + 1 >= size or data[at] != 0xFF:
            raise _Unreadable("no marker")
        marker = data[at + 1]
        if marker == 0xD9:
            out.append(b"\xff\xd9")
            break  # what follows is not this picture: a phone's second picture, with metadata of its own
        if at + 4 > size:
            raise _Unreadable("cut off")
        length = struct.unpack(">H", data[at + 2:at + 4])[0]
        body = data[at + 4:at + 2 + length]
        if length < 2 or len(body) != length - 2:
            raise _Unreadable("cut off")
        if marker == 0xE1 and body.startswith(_EXIF) and rotation is None:
            rotation = blocks.orientation(body)
        if _jpeg_allowed(marker, body):
            out.append(data[at:at + 2 + length])
        at += 2 + length
        if marker == 0xDA:  # the compressed picture follows, up to the next real marker
            found = _NEXT_MARKER.search(data, at)
            if not found:  # a photo that was cut off: keep what there is of it
                out.append(data[at:])
                return _with_rotation(out, rotation)
            out.append(data[at:found.start()])
            at = found.start()
    return _with_rotation(out, rotation)


def _with_rotation(out: list, rotation: Optional[bytes]) -> bytes:
    if rotation:
        at = 2 if len(out) > 1 and out[1].startswith(b"\xff\xe0") else 1  # JFIF comes first
        out.insert(at, b"\xff\xe1" + struct.pack(">H", len(rotation) + 2) + rotation)
    return b"".join(out)


# ---------- PNG ----------
_PNG_START = b"\x89PNG\r\n\x1a\n"
_PNG_ALLOWED = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"cICP", b"sBIT", b"bKGD",
                b"pHYs", b"acTL", b"fcTL", b"fdAT"}


def _png(data: bytes, blocks: _Blocks) -> bytes:
    out, at, rotation = [], len(_PNG_START), None
    while at + 12 <= len(data):
        blocks.next()
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        if at + 12 + length > len(data):
            break
        if kind == b"eXIf":
            rotation = blocks.orientation(data[at + 8:at + 8 + length])
        elif kind in _PNG_ALLOWED:
            out.append(data[at:at + 12 + length])
        at += 12 + length
        if kind == b"IEND":
            break
    if not out or not out[0][4:8] == b"IHDR":
        raise _Unreadable("no header")
    if out[-1][4:8] != b"IEND" and data[at + 4:at + 8] == b"IDAT":
        out.append(data[at:])  # cut off inside the picture: keep what there is of it
    if rotation:
        body = b"eXIf" + rotation.removeprefix(_EXIF)
        out.insert(1, struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body)))
    return _PNG_START + b"".join(out)


# ---------- WebP ----------
_WEBP_ALLOWED = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}


def _webp(data: bytes, blocks: _Blocks) -> bytes:
    out, at, rotation = [], 12, None
    while at + 8 <= len(data):
        blocks.next()
        kind, length = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        end = at + 8 + length + (length & 1)
        if kind == b"EXIF":
            rotation = blocks.orientation(data[at + 8:at + 8 + length])
        elif kind in _WEBP_ALLOWED:
            out.append(bytearray(data[at:end]))
        at = end
    if not out:
        raise _Unreadable("no picture")
    if out[0][:4] == b"VP8X" and len(out[0]) >= 9:
        out[0][8] = out[0][8] & ~0x0C | (0x08 if rotation else 0)  # which of EXIF and XMP are present
        if rotation:
            body = rotation.removeprefix(_EXIF)
            out.append(b"EXIF" + struct.pack("<I", len(body)) + body + b"\x00" * (len(body) & 1))
    chunks = b"".join(out)
    return b"RIFF" + struct.pack("<I", len(chunks) + 4) + b"WEBP" + chunks


# ---------- files with pictures inside ----------
_PDF_PHOTO = re.compile(rb"\xff(?:\xe1(..)(?:Exif\x00\x00|http://ns\.adobe\.com/)|\xed(..)Photoshop 3\.0\x00)", re.S)


def _overwritten(data: bytes) -> bytes:
    out, start, end = None, 0, 0  # the range that is not written yet
    for found in _PDF_PHOTO.finditer(data):
        at = found.start()
        stop = min(len(data), at + 2 + int.from_bytes(found.group(1) or found.group(2), "big"))
        if at + 4 <= end:  # blocks that claim to overlap are overwritten once
            end = max(end, stop)
            continue
        out = out or bytearray(data)
        out[start:end] = bytes(end - start)
        start, end = at + 4, max(at + 4, stop)
    if out is None:
        return data
    out[start:end] = bytes(end - start)
    return bytes(out)


def _docx(data: bytes, blocks: _Blocks) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as old:
        if sum(info.file_size for info in old.infolist()) > MAX_UNPACKED_BYTES:
            raise _Unreadable("too large when unpacked")
        changed = {}
        for info in old.infolist():
            if info.filename.startswith("word/media/"):  # not the preview that comes with a template
                picture = old.read(info)
                cleaned = _picture(picture, blocks)  # a ZIP file among them is not opened: it could hold another, without end
                if cleaned != picture:
                    changed[info.filename] = cleaned
        if not changed:
            return data
        new = io.BytesIO()
        with zipfile.ZipFile(new, "w") as target:
            for info in old.infolist():
                target.writestr(info, changed.get(info.filename) or old.read(info), compress_type=info.compress_type)
        return new.getvalue()


_DAMAGED = (_Unreadable, struct.error, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError)


def _picture(data: bytes, blocks: _Blocks) -> bytes:
    try:
        if data.startswith(b"\xff\xd8"):
            return _jpeg(data, blocks)
        if data.startswith(_PNG_START):
            return _png(data, blocks)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _webp(data, blocks)
    except _DAMAGED as exc:
        logger.warning("Metadata of a damaged picture is overwritten in place: %s", type(exc).__name__)
    return _overwritten(data)


def clean(data: bytes) -> bytes:
    """The same file without the camera's metadata. A file of another kind, or a damaged one, comes back with the metadata
    that can be recognised overwritten; whether it can be read at all is checked elsewhere."""
    if data.startswith(b"PK\x03\x04"):
        try:
            return _docx(data, _Blocks())
        except _DAMAGED as exc:
            logger.warning("Metadata in a damaged Word file is overwritten in place: %s", type(exc).__name__)
            return _overwritten(data)
    return _picture(data, _Blocks())
