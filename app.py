import codecs
import os
import re
import shutil
import tempfile
import time
import uuid
from datetime import datetime

from flask import Flask, render_template, request, send_file, redirect, url_for
from werkzeug.utils import secure_filename

from services.txt import redact_text
from services.img import process_image, count_regions
from services.docx import process_docx_file
from services.pdf import process_pdf_file
from services.others import process_other_file

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

# Finished, redacted files live here (never under static/) until they expire.
app.config['OUTPUT_FOLDER'] = os.environ.get('REDACTOR_OUTPUT_DIR') or os.path.join(
    tempfile.gettempdir(), 'redactor_outputs')
app.config['OUTPUT_TTL_SECONDS'] = int(os.environ.get('REDACTOR_OUTPUT_TTL', 15 * 60))

ALLOWED_EXTENSIONS = {'.txt', '.png', '.jpg', '.jpeg', '.docx', '.pdf', '.odt', '.html', '.md', '.epub', '.rtf'}
OUTPUT_ID_RE = re.compile(r'[0-9a-f]{32}')
OUTPUT_FILE_RE = re.compile(r'\.?[0-9a-f]{32}\.[a-z0-9.]+')

def text_only_counts(count):
    return {
        'signatures_detected': 0,
        'faces_detected': 0,
        'plates_detected': 0,
        'text_detected': count,
        'nsfw_detected': 0
    }

def calculate_threat_level(detection_counts):
    total_detections = sum(detection_counts.values())
    if total_detections == 0:
        return 5
    elif total_detections <= 3:
        return 25
    elif total_detections <= 6:
        return 50
    elif total_detections <= 10:
        return 75
    else:
        return 95

def build_base_data(security_level, detection_counts):
    return {
        'scan_id': f"CYBER-{uuid.uuid4().hex[:8].upper()}",
        'timestamp': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        'files_processed': 1,
        'sensitive_found': sum(detection_counts.values()),
        'redacted_count': sum(detection_counts.values()),
        'success_rate': 100,
        'threat_level': calculate_threat_level(detection_counts),
        'signatures_detected': detection_counts['signatures_detected'],
        'faces_detected': detection_counts['faces_detected'],
        'plates_detected': detection_counts['plates_detected'],
        'text_detected': detection_counts['text_detected'],
        'nsfw_detected': detection_counts['nsfw_detected'],
        'signatures_redacted': detection_counts['signatures_detected'],
        'faces_redacted': detection_counts['faces_detected'],
        'plates_redacted': detection_counts['plates_detected'],
        'text_redacted': detection_counts['text_detected'],
        'nsfw_redacted': detection_counts['nsfw_detected'],
        'security_level': security_level
    }

@app.route('/', methods=['GET', 'POST'])
def index():
    
    if request.method == 'POST':
        return upload_file()
    
    return render_template('index.html')

def upload_extension(filename):
    """Extension of the name the user sent (not of secure_filename's output, which drops
    non-ASCII names entirely)."""
    return os.path.splitext(filename)[1].lower()


def display_name(filename, ext):
    """A name that is safe to show, and safe inside the page's inline JavaScript string."""
    base = filename.replace('\\', '/').rsplit('/', 1)[-1]
    stem = secure_filename(os.path.splitext(base)[0])[:60] or 'upload'
    return stem + ext


def decode_text(data):
    """Decode an uploaded text file without ever failing: UTF-16 with BOM, UTF-8 (BOM ok),
    otherwise Windows-1252 with replacement characters."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode('utf-16')
        except UnicodeDecodeError:
            pass
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1252', errors='replace')


def reject(message, status=400):
    return message, status


def purge_expired_outputs():
    """Delete finished outputs older than OUTPUT_TTL_SECONDS. Only files this app named."""
    cutoff = time.time() - app.config['OUTPUT_TTL_SECONDS']
    try:
        entries = list(os.scandir(app.config['OUTPUT_FOLDER']))
    except FileNotFoundError:
        return
    for entry in entries:
        try:
            if OUTPUT_FILE_RE.fullmatch(entry.name) and entry.is_file() and entry.stat().st_mtime < cutoff:
                os.unlink(entry.path)
        except OSError:
            pass


def publish_output(path, ext):
    """Move a finished file into the output folder under a fresh random id and return the id.
    The id is unrelated to anything the user sent."""
    file_id = uuid.uuid4().hex
    folder = os.path.abspath(app.config['OUTPUT_FOLDER'])
    os.makedirs(folder, exist_ok=True)
    partial = os.path.join(folder, f'.{file_id}.part')
    shutil.move(path, partial)
    os.replace(partial, os.path.join(folder, file_id + ext))  # never visible half-written
    return file_id


@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return redirect('/')

    file = request.files['file']
    if not file.filename:
        return redirect('/')

    # Decide from the name alone, before a single byte is written to disk.
    file_ext = upload_extension(file.filename)
    if file_ext not in ALLOWED_EXTENSIONS:
        return reject('Unsupported file type.')
    shown_name = display_name(file.filename, file_ext)

    redact_ocr = request.form.get('redact_ocr') == 'on'
    redact_meta = request.form.get('redact_meta') == 'on'
    redact_face = request.form.get('redact_face') == 'on'
    redact_license_plate = request.form.get('redact_license_plate') == 'on'
    redact_signature = request.form.get('redact_signature') == 'on'
    redact_nsfw = request.form.get('redact_nsfw') == 'on'
    is_document = request.form.get('doc_check') == 'on'
    security_level = request.form.get('security_level', 'standard')
    flags = (redact_ocr, redact_meta, redact_face, redact_license_plate, redact_signature, redact_nsfw, is_document)

    purge_expired_outputs()

    # Everything for this request (the original, intermediates, the unpublished result) lives in
    # one private directory that is removed in `finally`, whatever happens.
    work_dir = tempfile.mkdtemp(prefix='redactor_')
    try:
        upload_path = os.path.join(work_dir, 'input' + file_ext)
        file.save(upload_path)

        redacted_text = None
        if file_ext == '.txt':
            with open(upload_path, 'rb') as f:
                original_text = decode_text(f.read())
            redacted_text, text_count = redact_text(original_text)
            detection_counts = text_only_counts(text_count)
            output_path, output_ext = os.path.join(work_dir, 'output.txt'), '.txt'
            with open(output_path, 'w', encoding='utf-8', newline='') as f:
                f.write(redacted_text)
            file_type = 'text'

        elif file_ext in ('.png', '.jpg', '.jpeg'):
            output_path, region_info = process_image(upload_path, *flags)
            output_ext = os.path.splitext(output_path)[1]
            detection_counts = count_regions(region_info)
            file_type = 'image'

        elif file_ext == '.docx':
            output_path, detection_counts = process_docx_file(upload_path, *flags)
            output_ext = '.docx'
            file_type = 'word'

        elif file_ext == '.pdf':
            output_path, detection_counts = process_pdf_file(upload_path, *flags)
            output_ext = '.pdf'
            file_type = 'pdf'

        else:
            output_path, text_count = process_other_file(upload_path, file_ext)
            output_ext = file_ext
            detection_counts = text_only_counts(text_count)
            file_type = 'file'

        file_id = publish_output(output_path, output_ext)
        base_data = build_base_data(security_level, detection_counts)
        return render_template('result.html',
                               redacted_text=redacted_text,
                               processed_files=[{
                                   'name': shown_name,
                                   'type': file_type,
                                   'extension': file_ext[1:].upper(),
                                   'status': 'secure',
                                   'sensitive_count': sum(detection_counts.values()),
                                   'download_url': url_for('download_file', file_id=file_id)
                               }],
                               **base_data)

    except Exception as e:
        app.logger.error("Upload failed: %s", type(e).__name__)
        error_data = {
            'scan_id': f"CYBER-{uuid.uuid4().hex[:8].upper()}",
            'timestamp': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            'files_processed': 0,
            'sensitive_found': 0,
            'redacted_count': 0,
            'success_rate': 0,
            'threat_level': 95,
            'error_message': str(e)
        }
        return render_template('result.html', **error_data)

    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@app.route('/download/<file_id>')
def download_file(file_id):
    """Serve a finished output by its random id. Nothing else can be reached from here."""
    if not OUTPUT_ID_RE.fullmatch(file_id):
        return "File not found", 404
    folder = os.path.abspath(app.config['OUTPUT_FOLDER'])
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return "File not found", 404
    for name in names:
        stem, ext = os.path.splitext(name)
        if stem == file_id and ext in ALLOWED_EXTENSIONS:
            response = send_file(os.path.join(folder, name), as_attachment=True, download_name=f'redacted{ext}')
            response.headers['Cache-Control'] = 'no-store'
            return response
    return "File not found", 404


if __name__ == '__main__':
    # Werkzeug's debugger allows remote code execution, so it is opt-in only.
    app.run(debug=os.environ.get('REDACTOR_DEBUG') == '1')