import os

import cv2

from services.addons.yolo_onnx import YoloOnnxDetector

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "best.onnx")
_detector = YoloOnnxDetector(MODEL_PATH)


def signature_detector():
    return _detector


def detect_signatures(input_path, conf_threshold=0.75):
    """
    Detect signatures in the image and return their bounding box coordinates.
    """
    image = cv2.imread(input_path)
    if image is None:
        raise ValueError(f"Image not found or unable to load: {input_path}")

    return [
        (int(x1), int(y1), int(x2 - x1), int(y2 - y1))
        for (x1, y1, x2, y2), _ in _detector.detect(image, conf_threshold)
    ]
