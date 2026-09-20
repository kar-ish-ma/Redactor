import os

import cv2
import numpy as np

from services.addons.faceBlur import detect_faces
from services.addons.digiSignBlur import detect_signatures
from services.addons.digiSignBlur2 import detect_signatures_doc
from services.addons.numPlateBlur import detect_license_plates
from services.addons.removeMetadata import remove_metadata
from services.addons.ocrBlur import detect_text_with_ocr

# Opaque black (BGR). Redaction destroys the pixels; nothing is kept that could restore them.
FILL_COLOR = (0, 0, 0)


def redact_regions(image, boxes, fill=FILL_COLOR):
    """Paint every (x, y, w, h) box with an opaque fill, in place, in a single pass.

    The boxes are merged into one mask first, so overlapping or duplicate boxes cannot
    interfere with each other and the result does not depend on their order or number.
    Boxes are clipped to the image.
    """
    height, width = image.shape[:2]
    mask = np.zeros((height, width), dtype=bool)
    for x, y, w, h in boxes:
        x0, y0 = max(int(x), 0), max(int(y), 0)
        x1, y1 = min(int(x + w), width), min(int(y + h), height)
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = True
    image[mask] = fill
    return image


def count_regions(region_info):
    """Turn a list of {"category": ..., "region": ...} dicts (as produced by
    process_image and aggregated by process_docx_file/process_pdf_file) into
    a detection-counts dict keyed the same way as calculate_threat_level expects.
    """
    counts = {
        'signatures_detected': 0,
        'faces_detected': 0,
        'plates_detected': 0,
        'text_detected': 0,
        'nsfw_detected': 0
    }
    category_to_key = {
        'face': 'faces_detected',
        'signature': 'signatures_detected',
        'license_plate': 'plates_detected',
        'ocr_text': 'text_detected',
    }
    for region in region_info:
        key = category_to_key.get(region.get('category'))
        if key:
            counts[key] += 1
    return counts

def process_image(file_path, redact_ocr, redact_meta, redact_face, redact_license_plate, redact_signature, redact_nsfw, is_document):
    if redact_meta:
        no_metadata_path = os.path.splitext(file_path)[0] + '_no_metadata' + os.path.splitext(file_path)[1]
        remove_metadata(file_path, no_metadata_path)
    else:
        no_metadata_path = file_path  
    
    image = cv2.imread(no_metadata_path)
    if image is None:
        raise ValueError("Image could not be read")
    blur_regions = []
    region_info = []
    
    # Face Detection
    if redact_face:
        face_boxes = detect_faces(no_metadata_path)
        blur_regions.extend(face_boxes)
        for (x, y, w, h) in face_boxes:
            region_info.append({
                "category": "face",
                "region": {"x": int(x), "y": int(y), "width": int(w), "height": int(h)}
            })
    
    # Signature Detection
    if redact_signature:
        if is_document:
            signature_boxes = detect_signatures_doc(no_metadata_path)
        else:
            signature_boxes = detect_signatures(no_metadata_path)
        blur_regions.extend(signature_boxes)
        for (x, y, w, h) in signature_boxes:
            region_info.append({
                "category": "signature",
                "region": {"x": int(x), "y": int(y), "width": int(w), "height": int(h)}
            })
    
    # License Plate Detection
    if redact_license_plate and not is_document:
        license_plate_boxes = detect_license_plates(no_metadata_path)
        blur_regions.extend(license_plate_boxes)
        for (x, y, w, h) in license_plate_boxes:
            region_info.append({
                "category": "license_plate",
                "region": {"x": int(x), "y": int(y), "width": int(w), "height": int(h)}
            })
    
    # OCR Text Detection
    if redact_ocr:
        text_boxes = detect_text_with_ocr(no_metadata_path)
        blur_regions.extend(text_boxes)
        for (x, y, w, h) in text_boxes:
            region_info.append({
                "category": "ocr_text",
                "region": {"x": int(x), "y": int(y), "width": int(w), "height": int(h)}
            })
    
    # NSFW Detection (you'll need to implement this or remove if not available)
    if redact_nsfw:
        # Placeholder - implement NSFW detection if you have it
        # nsfw_boxes = detect_nsfw_content(no_metadata_path)
        # detection_counts['nsfw_detected'] = len(nsfw_boxes)
        # blur_regions.extend(nsfw_boxes)
        pass
    
    # One opaque fill over the merged boxes, then a single save.
    final_output_path = os.path.splitext(no_metadata_path)[0] + '_final_output' + os.path.splitext(no_metadata_path)[1]
    redact_regions(image, blur_regions)
    if not cv2.imwrite(final_output_path, image):
        raise ValueError("Redacted image could not be written")

    return final_output_path, region_info
