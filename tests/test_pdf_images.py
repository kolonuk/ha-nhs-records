import struct
import zlib

from custom_components.nhs_records import documents as d


def _pdf(objects: list[bytes]) -> bytes:
    body = b"%PDF-1.4\n"
    for i, o in enumerate(objects, start=1):
        body += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    return body + b"trailer\n<< /Root 1 0 R >>\n%%EOF"


def _stream(header: bytes, data: bytes) -> bytes:
    return b"<< " + header + b" /Length 9 0 R >>\nstream\n" + data + b"\nendstream"


def test_embedded_jpeg_pages_are_returned_as_they_are():
    jpeg = b"\xff\xd8\xff\xe0" + b"jpegbytes" * 5 + b"\xff\xd9"
    pdf = _pdf([b"<< /Type /Catalog >>", _stream(b"/Type /XObject /Subtype /Image /Width 4 /Height 2 /Filter /DCTDecode", jpeg)])
    assert d.pdf_page_images(pdf) == [(jpeg, "image/jpeg")]


def test_raw_rgb_bitmap_pages_become_valid_png_files():
    w, h = 3, 2
    raw = bytes(range(w * h * 3))
    pdf = _pdf([b"<< /Type /Catalog >>",
                _stream(f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /BitsPerComponent 8 /ColorSpace /DeviceRGB /Filter /FlateDecode".encode(), zlib.compress(raw))])
    (png, mime), = d.pdf_page_images(pdf)
    assert mime == "image/png" and png.startswith(b"\x89PNG\r\n\x1a\n")
    ihdr = png[16:29]
    assert struct.unpack(">IIBBBBB", ihdr) == (w, h, 8, 2, 0, 0, 0)
    idat = png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8]
    rows = zlib.decompress(idat)
    assert rows == b"\x00" + raw[:9] + b"\x00" + raw[9:]  # one filter byte per row, then the pixels


def test_pdfs_without_images_and_unsupported_bitmaps_give_nothing():
    assert d.pdf_page_images(_pdf([b"<< /Type /Catalog >>"])) == []
    cmyk = _stream(b"/Type /XObject /Subtype /Image /Width 1 /Height 1 /BitsPerComponent 8 /ColorSpace /DeviceCMYK /Filter /FlateDecode", zlib.compress(b"abcd"))
    assert d.pdf_page_images(_pdf([cmyk])) == []


def test_at_most_a_few_pages_are_returned():
    jpeg = b"\xff\xd8\xff" + b"x" * 10
    objs = [_stream(b"/Subtype /Image /Filter /DCTDecode", jpeg) for _ in range(8)]
    assert len(d.pdf_page_images(_pdf(objs))) == d.MAX_PDF_PAGES
