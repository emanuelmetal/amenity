"""The QR of an access link. Invented token."""

import pytest

from alas3 import links


def test_qr_reads_back_as_the_link(tmp_path):
    import cv2

    url = "https://example.com/acceso?k=abcDEF0123456789_-abcDEF0123456789abcDEF012"
    path = links.qr(url, tmp_path / "qr.png")
    assert cv2.QRCodeDetector().detectAndDecode(cv2.imread(str(path)))[0] == url


def test_qr_needs_a_link(tmp_path):
    with pytest.raises(SystemExit):
        links.qr("", tmp_path / "qr.png")
    assert not (tmp_path / "qr.png").exists()
