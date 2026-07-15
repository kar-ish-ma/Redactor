from docx import Document
import os
import tempfile
import json

from services.addons.direct import apply_direct_redaction  # Uses apply_direct_redaction
from services.img import process_image, count_regions  # Uses process_image

def process_docx_file(docx_file, redact_ocr, redact_meta, redact_face, redact_license_plate, redact_signature, redact_nsfw, is_document):
    """
    Process a .docx file by redacting text and encrypting images. Also logs detection info in a JSON file.
    Returns (redacted_docx_path, detection_counts).
    """
    doc = Document(docx_file)
    upload_folder = 'static/uploads'
    detection_log = []
    text_redaction_count = 0

    # 1. Fixing TEXT Redaction
    for para in doc.paragraphs:
        original_text = para.text.strip()
        if original_text:
            redacted_text, count = apply_direct_redaction(original_text)
            text_redaction_count += count
            para.clear()
            para.add_run(redacted_text)

    # 2. Handling IMAGE Redaction
    image_replacements = {}

    for rel in doc.part.rels.values():
        if "image" in rel.target_ref:
            image_data = rel.target_part.blob
            image_filename = os.path.join(upload_folder, os.path.basename(rel.target_ref))

            # Save the original image temporarily
            with open(image_filename, "wb") as f:
                f.write(image_data)

            # Process the image using img.py
            processed_image, region_info = process_image(
                image_filename, redact_ocr, redact_meta, redact_face,
                redact_license_plate, redact_signature, redact_nsfw,
                is_document
            )

            # Store the processed image for later replacement
            with open(processed_image, "rb") as img_file:
                image_replacements[rel.target_ref] = img_file.read()

            # Add detection info to log
            for region in region_info:
                detection_log.append({
                    "image": rel.target_ref,
                    "region": region["region"],
                    "category": region["category"]
                })

    # Replace original images with processed images
    for rel in doc.part.rels.values():
        if rel.target_ref in image_replacements:
            rel.target_part._blob = image_replacements[rel.target_ref]

    # 3. Save the Redacted Document
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix='.docx')
    doc.save(temp_file.name)

    # 4. Write detection log JSON in static/uploads
    json_filename = os.path.splitext(os.path.basename(docx_file))[0] + '.json'
    json_path = os.path.join('static', 'uploads', json_filename)
    with open(json_path, 'w', encoding='utf-8') as jf:
        json.dump(detection_log, jf, indent=2)

    # 5. Aggregate detection counts (image regions + text redactions)
    detection_counts = count_regions(detection_log)
    detection_counts['text_detected'] += text_redaction_count

    return temp_file.name, detection_counts
