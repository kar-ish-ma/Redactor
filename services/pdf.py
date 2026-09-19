import fitz
import tempfile
import os
from services.txt import redact_text
from services.img import process_image, count_regions

def process_pdf_file(file_path, redact_ocr, redact_meta, redact_face, redact_license_plate, redact_signature, redact_nsfw, is_document):
    """
    Process a PDF file: redact text, process images, and return the path to the
    redacted file plus a detection_counts dict. file_path must already point to
    a saved PDF on disk.
    """
    doc = None
    # Temporary files go next to the input, inside the caller's private work directory.
    work_dir = os.path.dirname(os.path.abspath(file_path))

    try:

        doc = fitz.Document(file_path)
        redacted_pdf = fitz.Document()

        detection_counts = {
            'signatures_detected': 0,
            'faces_detected': 0,
            'plates_detected': 0,
            'text_detected': 0,
            'nsfw_detected': 0
        }

        for page_num in range(len(doc)):
            page = doc.load_page(page_num)
            text = page.get_text("text")


            redacted_text, text_count = redact_text(text)
            detection_counts['text_detected'] += text_count


            redacted_page = redacted_pdf.new_page(width=page.rect.width, height=page.rect.height)


            redacted_page.insert_text((72, 72), redacted_text, fontsize=12, color=(0, 0, 0))


            image_list = page.get_images(full=True)
            for img_index, img in enumerate(image_list):
                xref = img[0]
                image_bytes = doc.extract_image(xref)["image"]


                with tempfile.NamedTemporaryFile(delete=False, suffix=".png", dir=work_dir) as temp_img_file:
                    temp_img_file.write(image_bytes)
                    temp_img_file.flush()


                processed_img_path, region_info = process_image(
                    temp_img_file.name, redact_ocr, redact_meta, redact_face,
                    redact_license_plate, redact_signature, redact_nsfw, is_document
                )

                image_counts = count_regions(region_info)
                for key, value in image_counts.items():
                    detection_counts[key] += value


                if not processed_img_path or not os.path.exists(processed_img_path):
                    raise RuntimeError(f"Processed image file is invalid or missing: {processed_img_path}")


                if os.path.getsize(processed_img_path) == 0:
                    raise RuntimeError(f"Processed image file is empty: {processed_img_path}")


                processed_img = fitz.Document(processed_img_path)
                image_rect = page.get_image_rects(xref)[0]
                redacted_page.insert_image(image_rect, stream=processed_img.extract_image(0)["image"])


                processed_img.close()


        output_fd, output_path = tempfile.mkstemp(suffix='.pdf', dir=work_dir)
        os.close(output_fd)
        redacted_pdf.save(output_path)

        if os.path.getsize(output_path) == 0:
            raise RuntimeError(f"Redacted PDF file is empty: {output_path}")


        redacted_pdf.close()
        doc.close()

        return output_path, detection_counts

    except Exception as e:
        if doc is not None and not doc.is_closed:
            doc.close()
        raise RuntimeError(f"Error processing PDF: {str(e)}")
