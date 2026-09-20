import os

import cv2
import pytesseract

from services.addons.yolo_onnx import YoloOnnxDetector

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "numPlateDetecModel.onnx")
_detector = YoloOnnxDetector(MODEL_PATH)

if os.environ.get("TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]
elif os.name == "nt":
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def plate_detector():
    return _detector


def has_large_text(license_plate_roi, text_threshold=20):
    """
    Function to check if the detected license plate has significant text using Tesseract OCR.
    """
    gray_roi = cv2.cvtColor(license_plate_roi, cv2.COLOR_BGR2GRAY)
    extracted_text = pytesseract.image_to_string(gray_roi, config='--psm 6')
    return len(extracted_text) > text_threshold


def detect_plate_boxes(img, conf_threshold=0.25):
    """
    Run the plate model on a BGR image and return (x, y, w, h) boxes, before OCR filtering.
    """
    boxes = []
    for box, _ in _detector.detect(img, conf_threshold):
        x1, y1, x2, y2 = map(int, box)
        boxes.append((x1, y1, x2 - x1, y2 - y1))
    return boxes


def detect_license_plates(image_path):
    """
    Detect license plates in an image and return their bounding box coordinates.
    """
    img = cv2.imread(image_path)
    if img is None:
        raise ValueError(f"Image not found or unable to load: {image_path}")

    license_plate_boxes = []
    for x, y, w, h in detect_plate_boxes(img):
        if not has_large_text(img[y:y + h, x:x + w]):
            license_plate_boxes.append((x, y, w, h))

    return license_plate_boxes
