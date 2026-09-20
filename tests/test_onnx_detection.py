"""The ONNX models must reproduce the original PyTorch detections.

tests/fixtures/golden_detections.json was recorded from best.pt and
numPlateDetecModel.pt with ultralytics 8.2.88 (scripts/make_golden.py).
"""
import json
import os
import re
import subprocess
import sys

import cv2
import pytest

from conftest import FIXTURES, ROOT

IMAGES = os.path.join(FIXTURES, "images")
with open(os.path.join(FIXTURES, "golden_detections.json"), encoding="utf-8") as f:
    GOLDEN = json.load(f)

TRAINING_PACKAGES = {"torch", "torchvision", "ultralytics", "tensorflow", "tensorflow-intel", "keras"}

IOU_MIN = 0.98
CONF_TOL = 0.01
PIXEL_TOL = 2


def requirement_names(path):
    names = set()
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line and not line.startswith("-"):
                names.add(re.split(r"[<>=!~\[; @]", line, maxsplit=1)[0].lower().replace("_", "-"))
    return names


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def assert_detections_match(actual, expected):
    """actual: list of (xyxy, conf); expected: golden dicts. Order-independent."""
    assert len(actual) == len(expected), f"expected {len(expected)} detections, got {len(actual)}: {actual}"
    remaining = list(actual)
    for exp in expected:
        best = max(remaining, key=lambda d: iou(d[0], exp["xyxy"]))
        assert iou(best[0], exp["xyxy"]) >= IOU_MIN, (best, exp)
        assert abs(best[1] - exp["conf"]) <= CONF_TOL, (best, exp)
        remaining.remove(best)


def as_app_boxes(expected):
    return sorted((int(x1), int(y1), int(x2 - x1), int(y2 - y1)) for x1, y1, x2, y2 in (e["xyxy"] for e in expected))


def assert_app_boxes_close(actual, expected):
    actual, expected = sorted(actual), as_app_boxes(expected)
    assert len(actual) == len(expected), (actual, expected)
    for a, e in zip(actual, expected):
        assert all(abs(p - q) <= PIXEL_TOL for p, q in zip(a, e)), (a, e)


def test_runtime_modules_do_not_import_training_frameworks():
    code = (
        "import sys, services.img, services.addons.digiSignBlur, services.addons.numPlateBlur;"
        "loaded = sorted(m for m in ('torch', 'ultralytics', 'tensorflow') if m in sys.modules);"
        "print(','.join(loaded)); sys.exit(1 if loaded else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_runtime_requirements_exclude_training_frameworks():
    runtime = requirement_names("requirements.txt")
    assert "onnxruntime" in runtime
    assert not runtime & TRAINING_PACKAGES, runtime & TRAINING_PACKAGES
    assert {"torch", "ultralytics", "tensorflow"} <= requirement_names("requirements-train.txt")


@pytest.mark.needs_models
def test_models_load_independent_of_working_directory(tmp_path, monkeypatch):
    from services.addons import digiSignBlur

    monkeypatch.chdir(tmp_path)
    assert digiSignBlur.detect_signatures(os.path.join(IMAGES, "img-122.jpg"))


@pytest.mark.needs_models
@pytest.mark.parametrize("name", sorted(GOLDEN["signature"]))
def test_signature_detections_match_pytorch(name):
    from services.addons.digiSignBlur import detect_signatures, signature_detector

    path = os.path.join(IMAGES, name)
    expected = GOLDEN["signature"][name]
    assert_detections_match(signature_detector().detect(cv2.imread(path), conf_threshold=0.75), expected)
    assert_app_boxes_close(detect_signatures(path), expected)


@pytest.mark.needs_models
@pytest.mark.parametrize("name", sorted(GOLDEN["license_plate"]))
def test_license_plate_detections_match_pytorch(name):
    from services.addons.numPlateBlur import detect_plate_boxes, plate_detector

    img = cv2.imread(os.path.join(IMAGES, name))
    expected = GOLDEN["license_plate"][name]
    assert_detections_match(plate_detector().detect(img, conf_threshold=0.25), expected)
    assert_app_boxes_close(detect_plate_boxes(img), expected)
