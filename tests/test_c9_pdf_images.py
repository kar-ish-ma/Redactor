"""Regression test for AUDIT.md C9: pdf.py crashed on any PDF containing an image."""
import fitz
import numpy as np
from PIL import Image

from services import pdf as pdf_mod


def test_pdf_with_embedded_image(tmp_path, monkeypatch):
    img = tmp_path / "pic.png"
    Image.fromarray(np.random.default_rng(1).integers(0, 256, (40, 40, 3), dtype=np.uint8)).save(img)
    src = tmp_path / "in.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "hello")
    page.insert_image(fitz.Rect(100, 100, 200, 200), filename=str(img))
    doc.save(src)
    doc.close()

    monkeypatch.setattr(pdf_mod, "process_image", lambda p, *a: (p, []))
    monkeypatch.setattr(pdf_mod, "count_regions", lambda r: {})
    out = pdf_mod.process_pdf_file(str(src), False, False, False, False, False, False, False)
    out_path = out[0]
    assert len(fitz.open(out_path)[0].get_images()) == 1
