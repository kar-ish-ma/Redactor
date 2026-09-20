"""Regression tests for AUDIT.md C5 (reversible XOR with a hardcoded key) and C6
(overlapping regions cancelled each other out): boxes are merged into one mask, filled
opaquely in a single pass, and the image is written once."""
import io
import pathlib

import cv2
import numpy as np
import pytest
from docx import Document
from PIL import Image

from conftest import FIXTURES, ROOT

FACE = [(10, 10, 40, 40)]
SIGNATURE = [(30, 30, 40, 40)]          # overlaps the face box heavily
PLATE = [(100, 100, 30, 20)]
OCR = [(15, 15, 20, 20), (30, 30, 40, 40)]  # one inside both, one an exact duplicate of the signature box
ALL_BOXES = FACE + SIGNATURE + PLATE + OCR


def noisy_png(tmp_path, size=(120, 160)):
    """Random noise: any surviving original pixel is unmistakable."""
    rng = np.random.default_rng(7)
    arr = rng.integers(1, 256, (*size, 3), dtype=np.uint8)  # never 0, so a black fill is distinguishable
    path = str(tmp_path / "noise.png")
    assert cv2.imwrite(path, arr)
    return path, arr


def run_pipeline(monkeypatch, path):
    import services.img as img

    monkeypatch.setattr(img, "detect_faces", lambda p: list(FACE))
    monkeypatch.setattr(img, "detect_signatures", lambda p: list(SIGNATURE))
    monkeypatch.setattr(img, "detect_license_plates", lambda p: list(PLATE))
    monkeypatch.setattr(img, "detect_text_with_ocr", lambda p: list(OCR))
    out, regions = img.process_image(path, True, False, True, True, True, False, False)
    return cv2.imread(out), regions


def union_mask(shape, boxes):
    mask = np.zeros(shape[:2], bool)
    for x, y, w, h in boxes:
        mask[y:y + h, x:x + w] = True
    return mask


def test_every_pixel_in_every_box_is_the_fill_colour_and_nothing_else_changes(tmp_path, monkeypatch):
    path, original = noisy_png(tmp_path)
    result, regions = run_pipeline(monkeypatch, path)
    mask = union_mask(original.shape, ALL_BOXES)
    assert len(regions) == len(ALL_BOXES)
    assert (result[mask] == 0).all(), "some pixels inside a detected box still hold original data"
    assert np.array_equal(result[~mask], original[~mask]), "pixels outside the boxes were altered"


def test_heavily_overlapping_boxes_stay_redacted(tmp_path, monkeypatch):
    """C6: with the XOR chain, a tile covered by two boxes came out as the original."""
    path, original = noisy_png(tmp_path)
    result, _ = run_pipeline(monkeypatch, path)
    both = union_mask(original.shape, FACE) & union_mask(original.shape, SIGNATURE)
    assert both.sum() >= 400, "test setup: the face and signature boxes should overlap a lot"
    assert (result[both] == 0).all()
    inside_all = np.zeros(original.shape[:2], bool)
    inside_all[30:50, 30:50] = True  # the face and signature boxes both cover this block
    assert (result[inside_all] == 0).all()


def test_redaction_cannot_be_undone_by_reapplying_anything(tmp_path, monkeypatch):
    path, original = noisy_png(tmp_path)
    result, _ = run_pipeline(monkeypatch, path)
    mask = union_mask(original.shape, ALL_BOXES)
    # the redacted area carries no information at all: it is one constant value
    assert len(np.unique(result[mask].reshape(-1, 3), axis=0)) == 1


def test_image_is_written_once_not_once_per_box(tmp_path, monkeypatch):
    path, _ = noisy_png(tmp_path)
    writes = []
    real_imwrite, real_save = cv2.imwrite, Image.Image.save
    monkeypatch.setattr(cv2, "imwrite", lambda *a, **k: writes.append("cv2") or real_imwrite(*a, **k))
    monkeypatch.setattr(Image.Image, "save", lambda self, *a, **k: writes.append("pil") or real_save(self, *a, **k))
    run_pipeline(monkeypatch, path)
    assert writes == ["cv2"], f"expected exactly one save, got {writes}"


def test_no_detections_still_produces_an_unchanged_copy(tmp_path, monkeypatch):
    import services.img as img

    path, original = noisy_png(tmp_path)
    for name in ("detect_faces", "detect_signatures", "detect_license_plates", "detect_text_with_ocr"):
        monkeypatch.setattr(img, name, lambda p: [])
    out, regions = img.process_image(path, True, False, True, True, True, False, False)
    assert regions == [] and np.array_equal(cv2.imread(out), original)


def test_boxes_partly_outside_the_image_are_clipped(tmp_path, monkeypatch):
    import services.img as img

    path, original = noisy_png(tmp_path)
    monkeypatch.setattr(img, "detect_faces", lambda p: [(-10, -10, 30, 30), (150, 110, 50, 50), (500, 500, 5, 5)])
    out, _ = img.process_image(path, False, False, True, False, False, False, False)
    result = cv2.imread(out)
    assert (result[:20, :20] == 0).all() and (result[110:, 150:] == 0).all()
    assert np.array_equal(result[30:100, 30:140], original[30:100, 30:140])


def test_the_reversible_scheme_and_its_key_are_gone_from_the_code():
    import services.img as img

    for name in ("secret_key", "encrypt_region", "logistic_map", "_TILE_SIZE"):
        assert not hasattr(img, name), name
    sources = [p for base in ("app.py", "services") for p in (pathlib.Path(ROOT, base).rglob("*.py") if base == "services" else [pathlib.Path(ROOT, base)])]
    for src in sources:
        text = src.read_text(encoding="utf-8")
        assert "mysecretkey" not in text and "encrypt_region" not in text, src


@pytest.mark.needs_models
def test_docx_embedded_images_still_go_through_the_pipeline(tmp_path):
    from services.docx import process_docx_file

    original_bytes = (pathlib.Path(FIXTURES) / "images" / "img-122.jpg").read_bytes()
    doc = Document()
    doc.add_paragraph("note keepme")
    doc.add_picture(io.BytesIO(original_bytes))
    src = tmp_path / "in.docx"
    doc.save(str(src))
    out, counts = process_docx_file(str(src), False, False, False, False, True, False, False)
    assert counts["signatures_detected"] >= 1
    blobs = [r.target_part.blob for r in Document(out).part.rels.values() if "image" in r.target_ref]
    assert len(blobs) == 1 and blobs[0] != original_bytes
    before = cv2.imdecode(np.frombuffer(original_bytes, np.uint8), cv2.IMREAD_COLOR)
    after = cv2.imdecode(np.frombuffer(blobs[0], np.uint8), cv2.IMREAD_COLOR)
    assert before.shape == after.shape and not np.array_equal(before, after)
    assert (after == 0).all(axis=2).sum() > 0, "no opaque fill in the embedded image"
