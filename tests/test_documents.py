import pytest

from custom_components.nhs_records import documents as d


@pytest.mark.parametrize("data, expected", [
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "doc"),
    (b"%PDF-1.4 ...", "pdf"),
    (b"{\\rtf1\\ansi hello}", "rtf"),
    (b"\x89PNG\r\n\x1a\n....", "png"),
    (b"\xff\xd8\xff\xe0....", "jpg"),
    (b"<!DOCTYPE html><html></html>", "html"),
    (b"  <HTML><body>x</body></HTML>", "html"),
    (b"just some plain text", "txt"),
])
def test_sniff_identifies_files_by_their_first_bytes(data, expected):
    assert d.sniff(data) == expected


def test_rtf_plain_paragraphs_and_special_characters():
    rtf = rb"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}{\colortbl;\red0\green0\blue0;}\f0\fs20 Hello\par World \'e9 caf\'e9 \u8364? done\line next\tab tabbed\par}"
    assert d.rtf_to_text(rtf) == "Hello\nWorld é café € done\nnext tabbed"


def test_rtf_skips_hidden_groups_and_keeps_escaped_braces():
    rtf = rb"{\rtf1{\*\generator Word;}{\info{\title Secret title}}Keep \{this\} and \\ slash{\pict\wmetafile8 0102}\par}"
    assert d.rtf_to_text(rtf) == "Keep {this} and \\ slash"


def test_extract_text_dispatches_by_content_not_by_the_label():
    assert d.extract_text(b"<html><body><p>Hello</p></body></html>") == "Hello"
    assert d.extract_text(b"{\\rtf1 Hi\\par}") == "Hi"
    assert d.extract_text(b"plain words") == "plain words"


@pytest.mark.parametrize("data", [b"%PDF-1.7 ...", b"\x89PNG\r\n\x1a\n....", b"\xff\xd8\xff\xe0...."])
def test_pdf_and_images_cannot_be_read_as_text(data):
    assert d.extract_text(data) is None


def _pdf(*lines: str) -> bytes:
    """A small but complete one-page PDF holding these lines of text."""
    shown = " ".join(f"({line}) Tj T*" for line in lines)
    content = f"BT /F1 12 Tf 14 TL 72 720 Td {shown} ET".encode()
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length %d>>\nstream\n%s\nendstream" % (len(content), content),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"xref\n0 6\n0000000000 65535 f \n" + table + b"trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(out)


def test_a_pdf_that_contains_text_is_read():
    lines = [f"Line {n}: your appointment in the example clinic is on 3 March" for n in range(5)]
    assert d.extract_text(_pdf(*lines)) == "\n".join(lines)


def test_a_pdf_with_only_a_page_stamp_is_left_for_the_scan_reader():
    assert d.extract_text(_pdf("Page 1")) is None


def test_a_corrupt_word_file_gives_none_not_an_exception():
    assert d.extract_text(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100) is None


def _docx(body: str, head: str = "") -> bytes:
    import io
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"""<?xml version="1.0"?>{head}<w:document
          xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
          xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><w:body>{body}</w:body></w:document>""")
    return out.getvalue()


def test_docx_paragraphs_tables_and_text_boxes():
    row = "<w:tr><w:tc><w:p><w:r><w:t>Dose</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>5mg</w:t></w:r></w:p></w:tc></w:tr>"
    box = "<w:p><w:r><mc:AlternateContent><mc:Choice><w:t>Box</w:t></mc:Choice><mc:Fallback><w:t>Box</w:t></mc:Fallback></mc:AlternateContent></w:r></w:p>"
    data = _docx(f'<w:p><w:pPr><w:tabs><w:tab/></w:tabs></w:pPr><w:r><w:t>Dear </w:t><w:t>Sam</w:t><w:br/><w:t>Hello</w:t></w:r></w:p><w:tbl>{row}</w:tbl>{box}')
    assert d.sniff(data) == "docx"
    assert d.extract_text(data) == "Dear Sam\nHello\nDose\n5mg\n\nBox"


def test_a_docx_with_entities_and_other_zip_files_are_not_read():
    import io
    import zipfile

    assert d.extract_text(_docx("<w:p/>", '<!DOCTYPE x [<!ENTITY a "b">]>')) is None
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("other.txt", "x")
    assert d.sniff(out.getvalue()) == "zip" and d.extract_text(out.getvalue()) is None


def test_read_gives_pictures_only_when_there_is_no_text_and_they_are_wanted():
    scan = _pdf("Page 1")
    assert d.read(scan).pictures == [] and len(d.read(scan, pictures=True).pictures) == 1
    assert d.read(b"plain words", pictures=True) == d.Content("txt", "plain words")
