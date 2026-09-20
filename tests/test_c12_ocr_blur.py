"""Regression test for AUDIT.md C12: ocrBlur redacted every word (tuple != word)."""
import numpy as np

from services.addons import ocrBlur


def test_ocr_redacts_only_the_secret(monkeypatch):
    words = ["Contact", "me", "at", "ABCDE1234F", "today"]
    data = {"text": words, "left": list(range(5)), "top": [0] * 5, "width": [9] * 5, "height": [9] * 5}
    monkeypatch.setattr(ocrBlur.cv2, "imread", lambda p: np.zeros((5, 5, 3), np.uint8))
    monkeypatch.setattr(ocrBlur.pytesseract, "image_to_data", lambda *a, **k: data)
    assert ocrBlur.detect_text_with_ocr("x.png") == [(3, 0, 9, 9)]
