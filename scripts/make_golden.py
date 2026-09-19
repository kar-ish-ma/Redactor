"""Record reference detections from the original PyTorch models.

Runs in the training environment (requirements-train.txt). The ONNX parity
tests in tests/test_onnx_detection.py compare onnxruntime output against the
JSON written here, so re-run this only when the .pt weights change.

    python scripts/make_golden.py
"""
import json
import os
import shutil

import cv2
import numpy as np
from ultralytics import YOLO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
IMAGES = os.path.join(FIXTURES, "images")
ADDONS = os.path.join(ROOT, "services", "addons")

# Signature images from the Ultralytics signature dataset (validation split).
SIGNATURE_IMAGES = ["img-122.jpg", "img-110.jpg", "img-146.jpg", "img-165.jpg", "Frame_108.jpg"]


def synthetic_car(path, plate_text, size):
    """Draw a cartoon car with a fake plate. No real vehicle or plate involved."""
    w, h = size
    img = np.full((h, w, 3), (90, 110, 120), np.uint8)
    cv2.rectangle(img, (150, 220), (750, 480), (40, 40, 160), -1)
    cv2.rectangle(img, (230, 120), (670, 240), (60, 60, 60), -1)
    cv2.circle(img, (260, 490), 55, (20, 20, 20), -1)
    cv2.circle(img, (640, 490), 55, (20, 20, 20), -1)
    x0, y0, pw, ph = 340, 380, 220, 60
    cv2.rectangle(img, (x0, y0), (x0 + pw, y0 + ph), (245, 245, 245), -1)
    cv2.rectangle(img, (x0, y0), (x0 + pw, y0 + ph), (0, 0, 0), 3)
    cv2.putText(img, plate_text, (x0 + 12, y0 + 43), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.imwrite(path, img)


def blank_page(path):
    img = np.full((1100, 850, 3), 255, np.uint8)
    for y in range(120, 1000, 40):
        cv2.line(img, (80, y), (770, y), (220, 220, 220), 1)
    cv2.imwrite(path, img)


def detections(result):
    return [
        {"xyxy": [round(float(v), 3) for v in box], "conf": round(float(conf), 5)}
        for box, conf in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist())
    ]


def main():
    os.makedirs(IMAGES, exist_ok=True)
    for name in SIGNATURE_IMAGES:
        shutil.copy(os.path.join(ROOT, "datasets", "signature", "valid", "images", name), IMAGES)
    synthetic_car(os.path.join(IMAGES, "synthetic_car_plate.png"), "KA01AB1234", (900, 600))
    synthetic_car(os.path.join(IMAGES, "synthetic_car_plate_wide.png"), "MH12 XY 9876", (1280, 720))
    blank_page(os.path.join(IMAGES, "blank_page.png"))

    signature = YOLO(os.path.join(ADDONS, "best.pt"))
    plate = YOLO(os.path.join(ADDONS, "numPlateDetecModel.pt"))

    golden = {"signature": {}, "license_plate": {}}
    for name in SIGNATURE_IMAGES + ["blank_page.png"]:
        path = os.path.join(IMAGES, name)
        # Same call the app made: predict(source=path, conf=0.75)
        golden["signature"][name] = detections(signature.predict(source=path, conf=0.75, verbose=False)[0])
    for name in ["synthetic_car_plate.png", "synthetic_car_plate_wide.png", "blank_page.png"]:
        # Same call the app made: model(bgr_array) with default conf=0.25
        img = cv2.imread(os.path.join(IMAGES, name))
        golden["license_plate"][name] = detections(plate(img, verbose=False)[0])

    with open(os.path.join(FIXTURES, "golden_detections.json"), "w", encoding="utf-8") as f:
        json.dump(golden, f, indent=2)
    print(json.dumps(golden, indent=2))


if __name__ == "__main__":
    main()
