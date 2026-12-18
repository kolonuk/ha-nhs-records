"""Turn the files the NHS App serves (letters, reports) into plain text, using only the standard library.

Supported: HTML, RTF, Word .doc and plain text. PDFs and images can't be read without OCR software, so
they give None. The NHS's own file-type label is not reliable, so files are identified by their first bytes.
"""
from __future__ import annotations

import re
import struct
import zlib

from .normalise import html_to_text

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def sniff(data: bytes) -> str:
    head = data[:16]
    if head.startswith(_OLE_MAGIC):
        return "doc"
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:200].lstrip().lower().startswith((b"<!doctype html", b"<html", b"<?xml")):
        return "html"
    return "txt"


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _tidy(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# ---- RTF

_RTF_SKIP = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "footer", "headerl", "headerr", "footerl",
             "footerr", "fldinst", "listtable", "listoverridetable", "rsidtbl", "themedata", "latentstyles",
             "datastore", "xmlnstbl", "object", "private", "revtbl", "generator", "filetbl"}


def rtf_to_text(data: bytes) -> str:
    text = data.decode("latin-1")
    out: list[str] = []
    stack: list[tuple[bool, int]] = []
    skip, uc = False, 1
    pending_skip = 0  # fallback characters following a \uN that must be ignored
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "{":
            stack.append((skip, uc))
            i += 1
            if text.startswith("\\*", i):
                skip = True
        elif c == "}":
            if stack:
                skip, uc = stack.pop()
            i += 1
        elif c == "\\":
            i += 1
            if i >= n:
                break
            c = text[i]
            if c.isalpha():
                m = re.compile(r"([a-zA-Z]+)(-?\d+)? ?").match(text, i)
                word, param = m.group(1), m.group(2)
                i = m.end()
                if word in _RTF_SKIP:
                    skip = True
                elif word == "uc" and param is not None:
                    uc = int(param)
                elif skip:
                    pass
                elif word in ("par", "line", "sect", "page"):
                    out.append("\n")
                elif word in ("tab", "cell"):
                    out.append("\t")
                elif word == "row":
                    out.append("\n")
                elif word == "u" and param is not None:
                    code = int(param)
                    out.append(chr(code if code >= 0 else code + 65536))
                    pending_skip = uc
                elif word in ("emdash", "endash"):
                    out.append("-")
                elif word in ("lquote", "rquote"):
                    out.append("'")
                elif word in ("ldblquote", "rdblquote"):
                    out.append('"')
            elif c == "'":
                try:
                    ch = bytes([int(text[i + 1:i + 3], 16)]).decode("cp1252", errors="replace")
                except ValueError:
                    ch = ""
                i += 3
                if pending_skip:
                    pending_skip -= 1
                elif not skip:
                    out.append(ch)
            else:
                i += 1
                if c in "{}\\" and not skip and not pending_skip:
                    out.append(c)
                elif c in "\r\n" and not skip:
                    out.append("\n")
                elif c == "~" and not skip:
                    out.append(" ")
                elif c == "_" and not skip:
                    out.append("-")
        else:
            i += 1
            if c in "\r\n":
                continue
            if pending_skip:
                pending_skip -= 1
            elif not skip:
                out.append(c)
    return _tidy("".join(out))


# ---- Word .doc (an OLE compound file holding a "WordDocument" stream)

_FREE, _END = 0xFFFFFFFF, 0xFFFFFFFE


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


class _Ole:
    def __init__(self, data: bytes) -> None:
        self.d = data
        self.ss = 1 << struct.unpack_from("<H", data, 0x1E)[0]
        self.mini_ss = 1 << struct.unpack_from("<H", data, 0x20)[0]
        self.cutoff = _u32(data, 0x38)
        fat_sectors = [_u32(data, 0x4C + 4 * k) for k in range(109)]
        difat = _u32(data, 0x44)
        while difat not in (_FREE, _END) and len(fat_sectors) < 100000:
            sec = self._sector(difat)
            per = self.ss // 4 - 1
            fat_sectors += [_u32(sec, 4 * k) for k in range(per)]
            difat = _u32(sec, 4 * per)
        self.fat: list[int] = []
        for s in fat_sectors:
            if s in (_FREE, _END):
                continue
            sec = self._sector(s)
            self.fat += list(struct.unpack_from(f"<{self.ss // 4}I", sec))
        self.entries = self._directory(_u32(data, 0x30))
        root = self.entries[0]
        self.mini_stream = self._chain(root[2], root[3]) if root[3] else b""
        self.minifat: list[int] = []
        if _u32(data, 0x3C) not in (_FREE, _END):
            raw = self._chain(_u32(data, 0x3C))
            self.minifat = list(struct.unpack_from(f"<{len(raw) // 4}I", raw))

    def _sector(self, n: int) -> bytes:
        o = (n + 1) * self.ss
        if o + self.ss > len(self.d) + self.ss:
            raise ValueError("sector out of range")
        return self.d[o:o + self.ss]

    def _chain(self, start: int, size: int | None = None) -> bytes:
        out, seen = [], 0
        while start not in (_END, _FREE) and seen < len(self.fat) + 1:
            out.append(self._sector(start))
            start = self.fat[start]
            seen += 1
        data = b"".join(out)
        return data if size is None else data[:size]

    def _directory(self, start: int) -> list[tuple[str, int, int, int]]:
        raw = self._chain(start)
        entries = []
        for k in range(len(raw) // 128):
            e = raw[k * 128:(k + 1) * 128]
            name_len = struct.unpack_from("<H", e, 0x40)[0]
            name = e[:max(0, name_len - 2)].decode("utf-16le", errors="replace")
            entries.append((name, e[0x42], _u32(e, 0x74), struct.unpack_from("<Q", e, 0x78)[0] & 0xFFFFFFFF))
        return entries

    def stream(self, name: str) -> bytes:
        for entry_name, kind, start, size in self.entries:
            if entry_name == name and kind == 2:
                if size < self.cutoff:
                    out, cur, seen = [], start, 0
                    while cur not in (_END, _FREE) and seen < len(self.minifat) + 1:
                        out.append(self.mini_stream[cur * self.mini_ss:(cur + 1) * self.mini_ss])
                        cur = self.minifat[cur]
                        seen += 1
                    return b"".join(out)[:size]
                return self._chain(start, size)
        raise KeyError(name)


def _clean_word_text(text: str) -> str:
    text = re.sub(r"\x13[^\x13\x14\x15]*\x14", "", text)       # field instructions, keep the field result
    text = re.sub(r"\x13[^\x13\x15]*\x15", "", text)             # fields without a result
    text = text.replace("\r", "\n").replace("\x0b", "\n").replace("\x0c", "\n").replace("\x07", "\t")
    text = text.replace("\xa0", " ").replace("\x1e", "-").replace("\x1f", "")
    text = re.sub(r"[\x00-\x08\x0e-\x1f\x13-\x15]", "", text)
    return _tidy(text)


def doc_to_text(data: bytes) -> str | None:
    try:
        ole = _Ole(data)
        word = ole.stream("WordDocument")
        if struct.unpack_from("<H", word, 0)[0] != 0xA5EC:
            return None
        flags = struct.unpack_from("<H", word, 0x0A)[0]
        table = ole.stream("1Table" if flags & 0x0200 else "0Table")
        cslw = struct.unpack_from("<H", word, 0x3E)[0]
        ccp_text = _u32(word, 0x4C)
        fc_lcb = 0x40 + cslw * 4 + 2
        fc_clx, lcb_clx = _u32(word, fc_lcb + 33 * 8), _u32(word, fc_lcb + 33 * 8 + 4)
        clx = table[fc_clx:fc_clx + lcb_clx]
        pos = 0
        while clx[pos] == 0x01:                       # skip any Prc entries
            pos += 3 + struct.unpack_from("<H", clx, pos + 1)[0]
        if clx[pos] != 0x02:
            return None
        lcb = _u32(clx, pos + 1)
        plc = clx[pos + 5:pos + 5 + lcb]
        pieces = (len(plc) - 4) // 12
        cps = struct.unpack_from(f"<{pieces + 1}I", plc)
        parts: list[str] = []
        for k in range(pieces):
            fc = _u32(plc, (pieces + 1) * 4 + k * 8 + 2)
            count = min(cps[k + 1], ccp_text) - cps[k]
            if count <= 0:
                break
            if fc & 0x40000000:
                start = (fc & 0x3FFFFFFF) // 2
                parts.append(word[start:start + count].decode("cp1252", errors="replace"))
            else:
                parts.append(word[fc:fc + count * 2].decode("utf-16le", errors="replace"))
        return _clean_word_text("".join(parts)) or None
    except (ValueError, KeyError, IndexError, struct.error):
        return None


# ---- PDF page images (scanned PDFs are just pictures of pages)

MAX_PDF_PAGES = 3
_MAX_BITMAP_BYTES = 40_000_000


def _png(width: int, height: int, channels: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    row = width * channels
    scan = b"".join(b"\x00" + raw[y * row:(y + 1) * row] for y in range(height))  # filter type 0 per row
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(scan, 6)) + chunk(b"IEND", b""))


def pdf_page_images(data: bytes) -> list[tuple[bytes, str]]:
    """Pictures (bytes, mime type) found in a PDF: JPEGs as they are, plain RGB or grey bitmaps as PNG."""
    out: list[tuple[bytes, str]] = []
    for m in re.finditer(rb"\d+ 0 obj\s*<<((?:(?!>>\s*stream)[\s\S])*?)>>\s*stream\r?\n", data):
        header = m.group(1)
        if not re.search(rb"/Subtype\s*/Image", header):
            continue
        end = data.find(b"endstream", m.end())
        if end < 0:
            continue
        raw = data[m.end():end]
        raw = raw[:-2] if raw.endswith(b"\r\n") else raw[:-1] if raw.endswith(b"\n") else raw
        if b"/DCTDecode" in header:
            out.append((raw, "image/jpeg"))
        elif b"/FlateDecode" in header and b"/Predictor" not in header and b"/BitsPerComponent 8" in header:
            w, h = re.search(rb"/Width\s+(\d+)", header), re.search(rb"/Height\s+(\d+)", header)
            channels = 3 if b"/DeviceRGB" in header else 1 if b"/DeviceGray" in header else 0
            if not (w and h and channels):
                continue
            width, height = int(w.group(1)), int(h.group(1))
            if width * height * channels > _MAX_BITMAP_BYTES:
                continue
            try:
                pixels = zlib.decompress(raw)
            except zlib.error:
                continue
            if len(pixels) == width * height * channels:
                out.append((_png(width, height, channels, pixels), "image/png"))
        if len(out) >= MAX_PDF_PAGES:
            break
    return out


def extract_text(data: bytes) -> str | None:
    kind = sniff(data)
    if kind == "html":
        return html_to_text(_decode(data)) or None
    if kind == "rtf":
        return rtf_to_text(data) or None
    if kind == "doc":
        return doc_to_text(data)
    if kind == "txt":
        return _tidy(_decode(data)) or None
    return None
