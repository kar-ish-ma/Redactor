import codecs
import gc
import os
import re
import shutil
import tempfile
import time
import traceback
import uuid
from datetime import datetime

from flask import Flask, g, abort, render_template, request, send_file, redirect, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

from services.txt import redact_text
from services.img import process_image, count_regions
from services.docx import process_docx_file
from services.pdf import process_pdf_file
from services.others import process_other_file
from services import audit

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


def format_size(num_bytes):
    return f'{num_bytes // (1024 * 1024)} MB' if num_bytes >= 1024 * 1024 else f'{num_bytes // 1024} KB'


def error_page(title, message, status, error_id=None):
    """The one place a failure is shown. Only fixed strings and an error id go into the page:
    never an exception message, a path, or anything the user uploaded."""
    return render_template('error.html', title=title, message=message, error_id=error_id,
                           upload_note=request.method == 'POST'), status


def server_error(exc):
    """Log the full traceback under a short random id and show the user only that id."""
    error_id = uuid.uuid4().hex[:8]
    g.error_id = error_id
    # The traceback is logged as text. A live exc_info would let a log handler keep the frames
    # (and any file handle a failed parse left open) alive, which blocks deleting the upload.
    app.logger.error('Request failed [error_id=%s]\n%s', error_id,
                     ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip())
    return error_page('Something went wrong',
                      "We couldn't process this file because of an internal error.",
                      500, error_id)


@app.errorhandler(HTTPException)
def handle_http_error(exc):
    code = exc.code or 500
    if code < 400:
        return exc
    if code >= 500:
        return server_error(exc)
    if code == 413:
        limit = format_size(app.config['MAX_CONTENT_LENGTH'])
        return error_page('File too large', f'That file is too large. The upload limit is {limit}.', 413)
    if code == 404:
        return error_page('Not found', 'That page or download is not available. Downloads expire after a few minutes.', 404)
    if code == 405:
        return error_page('Method not allowed', 'That action is not allowed here.', 405)
    return error_page('Request not accepted', 'The request could not be processed.', code)


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    return server_error(exc)


def remove_work_dir(path):
    """Delete a request's private directory. On Windows a handle left open by a failed parse
    can make the first attempt fail, so collect garbage and retry once."""
    shutil.rmtree(path, ignore_errors=True)
    if os.path.exists(path):
        gc.collect()
        shutil.rmtree(path, ignore_errors=True)
    if os.path.exists(path):
        app.logger.warning('Could not remove work directory %s', path)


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
        return error_page('Unsupported file type',
                          'That file type is not supported. Supported types: '
                          + ', '.join(sorted(ALLOWED_EXTENSIONS)) + '.',
                          400)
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
    stages, run_id, detection_counts, file_size, error_id = audit.Stages(), None, None, None, None
    option_names = [n for n, on in zip(('ocr', 'meta', 'face', 'license_plate', 'signature', 'nsfw', 'document'), flags) if on]
    try:
        upload_path = os.path.join(work_dir, 'input' + file_ext)
        stages.start('save')
        file.save(upload_path)
        file_size = os.path.getsize(upload_path)
        stages.start('redact')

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

        stages.start('publish')
        file_id = publish_output(output_path, output_ext)
        run_id = file_id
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
        response = server_error(e)
        error_id = g.error_id
        return response

    finally:
        stages.stop()
        audit.emit(run_id, file_ext, file_size, option_names, detection_counts, stages,
                   success=error_id is None, error_id=error_id)
        remove_work_dir(work_dir)


@app.route('/download/<file_id>')
def download_file(file_id):
    """Serve a finished output by its random id. Nothing else can be reached from here."""
    if not OUTPUT_ID_RE.fullmatch(file_id):
        abort(404)
    folder = os.path.abspath(app.config['OUTPUT_FOLDER'])
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        abort(404)
    for name in names:
        stem, ext = os.path.splitext(name)
        if stem == file_id and ext in ALLOWED_EXTENSIONS:
            response = send_file(os.path.join(folder, name), as_attachment=True, download_name=f'redacted{ext}')
            response.headers['Cache-Control'] = 'no-store'
            return response
    abort(404)


if __name__ == '__main__':
    # Werkzeug's debugger allows remote code execution, so it is opt-in only.
    app.run(debug=os.environ.get('REDACTOR_DEBUG') == '1')