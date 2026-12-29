"""Pages of a PDF without readable text become pictures for the AI."""
import struct

import pytest

from custom_components.nhs_records import documents as d

from tests.test_documents import _pdf


def test_each_page_becomes_a_png_of_the_whole_page():
    (image, mime), = d.pdf_page_images(_pdf("Hello"))
    assert mime == "image/png" and image.startswith(b"\x89PNG")
    width, height = struct.unpack(">II", image[16:24])
    assert abs(width - 1275) <= 1 and abs(height - 1650) <= 1  # 8.5 by 11 inches at 150 dots per inch


def test_blank_pages_are_skipped():
    assert d.pdf_page_images(_pdf("")) == []


@pytest.mark.parametrize("data", [b"%PDF-1.4 nothing here", b"%PDF-1.4", b""])
def test_a_damaged_pdf_gives_no_pictures_instead_of_failing(data):
    assert d.pdf_page_images(data) == []
