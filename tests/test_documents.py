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


def test_a_corrupt_word_file_gives_none_not_an_exception():
    assert d.extract_text(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100) is None
