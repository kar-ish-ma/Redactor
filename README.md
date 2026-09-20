# Redactor

[![CI](https://github.com/kar-ish-ma/Redactor/actions/workflows/ci.yml/badge.svg)](https://github.com/kar-ish-ma/Redactor/actions/workflows/ci.yml)

An offline, multimodal redaction tool. You upload one file (an image, a Word document, a PDF, a text file or a few other document formats), choose what to remove, and get back a redacted copy. Detection uses two small YOLOv8 models run on onnxruntime, an OpenCV face detector, Tesseract OCR and regular expressions. The web app is a Flask server that does all its processing on its own CPU and calls no external APIs. (The only outside request is the visitor's browser fetching Font Awesome icons from a CDN.) The web interface is branded "CyberRedact"; earlier notes called the project "RE-Dact Tool".

> **TODO: screenshot or demo GIF.** Add one image of the upload page and one of the result page here once the UI text has been cleaned up (see "Known limitations"). There are deliberately no screenshots or badges yet.

**Project status.** Work in progress on the `deploy-prep` branch, preparing for a public student demo. It is **not hosted anywhere and not ready to host**: several redaction paths are incomplete or unsafe (listed below), and there is no `Dockerfile`, CI or deployment guide yet. [`AUDIT.md`](AUDIT.md) is the full findings list; [`LOG.md`](LOG.md) records what has been done and decided.

---

## Features

### Working

Each item below has been run, and where noted is covered by the automated tests.

**Upload handling** (tested)
- Accepted types: `.txt .png .jpg .jpeg .docx .pdf .odt .html .md .epub .rtf`. The type is decided from the filename's extension *before* anything is written to disk; other types get a 400 page.
- Every request works in its own temporary directory outside `static/`. It is deleted when the request ends, on success and on error. Originals are never kept.
- The finished file is stored under a random 32-character id and downloaded from `/download/<id>`. Only that exact id shape is served. Outputs older than 15 minutes (configurable) are deleted the next time anyone uploads a file. Two people uploading the same filename at the same moment each get their own file back.
- Failures show a plain error page (HTTP 500, 400, 413, 404 or 405) with a short error ID and never the "scan complete" report. The full traceback goes to the server log under the same ID. The page never shows an exception message, a path or the uploaded filename.
- The server does not print or log document content or filenames. (Log tracebacks can include exception text.)
- Debug mode is off unless `REDACTOR_DEBUG=1` is set.
- Odd filenames (non-ASCII, paths, very long) work. Text files in UTF-8, UTF-16 or a legacy encoding are decoded instead of crashing; the output is UTF-8.

**Detection and redaction**
- **Signatures in images:** YOLOv8 model on onnxruntime (`best.onnx`, confidence 0.75). Output matches the original PyTorch model on the recorded test images (tested). A "document" option switches to a classical connected-component detector instead.
- **Licence plates in images:** YOLOv8 model on onnxruntime (`numPlateDetecModel.onnx`, confidence 0.25), with a Tesseract check that skips regions containing a lot of text. Detection parity is tested on synthetic images. The Tesseract step has not been run on this project's test machine. Skipped in "document" mode.
- **Faces in images:** OpenCV Haar cascade (frontal faces only). It runs, but has been tested only on an image with no faces.
- **Text in images:** Tesseract OCR, matched against the patterns below. (See the limitation about it marking every word.)
- **Text in `.docx`:** paragraph text goes through a narrower set of label patterns (`password:`, `api key:`, `secret key:`, `phone number:`, `email:` and a few ID labels) plus the pattern set below (phone, email, Aadhaar, PAN and so on). Embedded images go through the image pipeline.
- **Text in text-only PDFs, `.txt` and the "other" formats:** "label" patterns only, such as `password: ...`, `api key: ...`, `name: ...`, `email: ...`, `address: ...`. The matched line, label included, is replaced with `[REDACTED]`.
- **Pattern set** (`services/addons/patterns.py`, India-oriented): 10-digit phone numbers, Aadhaar, PAN, vehicle registration numbers, passport, voter ID, bank account numbers (9-18 digits), UPI IDs, email addresses, card numbers, IFSC codes.
- **Image redaction is permanent.** Every detected box (faces, signatures, plates, OCR text) is merged into one mask and painted opaque black in a single pass, then the image is saved once. Overlapping or duplicate boxes cannot undo each other, and no key or reversible step exists. The fill covers the detector's exact box; a lossy JPEG output may soften the pixels right at a box edge.
- **Metadata:** images are always re-encoded without EXIF. Text-only PDF output is rebuilt from scratch and carries none of the original metadata.

### Known limitations

These are real and currently open. Codes such as C5 refer to [`AUDIT.md`](AUDIT.md), which has the evidence and proposed fixes.

**Text redaction is incomplete.**
- `.txt`, PDF and "other" formats only use label patterns. A bare phone number, Aadhaar, PAN or card number with no label is left in place (C10).
- `.docx` skips tables, headers, footers and document properties such as the author name, even with the metadata option ticked (C11).
- The label patterns over-match. `username: x` becomes `user[REDACTED]`, and "the company name is Acme" loses "name is Acme" (S7).
- The OCR step boxes every recognised word, not only the sensitive ones, so ticking it blanks most of a text image (C12). This was shown with a stand-in for Tesseract.

**Format problems.**
- **PDFs that contain images fail** with an error page on the tested PyMuPDF version (C9). Text-only PDFs work but are rebuilt as plain text on blank pages, so layout, fonts, tables and vector graphics are lost (S4).
- **`.odt .html .md .epub .rtf`:** the redacted text is written as plain text into a file with the original extension, so ODT and EPUB outputs are not valid documents (S3). Only tested with Pandoc stubbed out.
- `.docx` rewriting drops run formatting such as bold and font size (S5).

**System tools.**
- `services/addons/numPlateBlur.py` hardcodes `C:\Program Files\Tesseract-OCR\tesseract.exe`. Plate detection and OCR will fail on Linux until that is fixed (C13).
- Tesseract and Pandoc have never been run on the machine used for development and testing, so the OCR, plate-filter and "other formats" paths are untested against real installs.

**Interface and reporting are not honest yet (S8, S9).**
- The page footer shows "AES-256 Encryption", "GDPR Compliant", "HIPAA Ready" and "ENCRYPTED CONNECTION ACTIVE", and the header says "SYSTEM SECURE". **None of these is true or measured.** Ignore them; they will be removed.
- The result page's "success rate" is a constant 100% and its "threat level" only reflects how many regions were found. Neither measures redaction quality.
- The NSFW option and the "security level" choice do nothing. The "remove metadata" box has no effect on images, because metadata is always removed.
- No accuracy figures are claimed anywhere, because none have been measured.

**Input limits and detection quality.**
- Only file size is limited (16 MB). There is no pixel-count limit, rate limit or processing timeout (S2).
- Output expiry is lazy: old files are only deleted when someone uploads, there is no background timer, and the download route does not check a file's age. On a quiet server a finished file can stay downloadable well past the 15 minutes, and stay on disk until the next upload.
- Face and OCR detection quality is unproven (S10).

**Project hygiene.**
- `requirements.txt` is a raw `pip freeze` of a research environment and cannot be used to install the app (S1). See Setup for the working package list.
- `api1.py`, `api2.py`, `ner/` and `pyredactkit/` are older side experiments (FastAPI wrappers, a BERT entity model, vendored code). They are not used by the web app, are not maintained and have their own problems (S11). Don't deploy them.

---

## Architecture

### Request flow

```
Browser form (templates/index.html)
   |  POST /upload  (multipart file + option checkboxes)
   v
app.py  upload_file()
   1. extension allowlist        -> 400 error page if the type is not allowed (nothing written)
   2. tempfile.mkdtemp()         -> a private work directory, outside static/
   3. dispatch on the extension:
        .txt              services/txt.py      label patterns
        .png .jpg .jpeg   services/img.py      process_image()  -> detectors (below)
        .docx             services/docx.py     text via addons/direct.py + patterns.py,
                                               embedded images via process_image()
        .pdf              services/pdf.py      text via txt.py, embedded images via process_image()
        .odt .html .md    services/others.py   Pandoc (pypandoc) -> txt.py
        .epub .rtf
   4. publish_output()           -> OUTPUT_FOLDER/<random 32-hex id>.<ext>
   5. finally: remove the work directory (retries once if Windows still holds a file open)
   v
result page  ->  GET /download/<id>  (only known ids; old files are purged on later uploads)
```

Any exception at step 3 or 4 goes to one handler that logs the traceback under a short error ID and renders `templates/error.html`.

### Image pipeline (`services/img.py`)

`process_image` runs the detectors you ticked on the image, gathers the bounding boxes, and obscures each one:

| Option | Detector | File |
|---|---|---|
| Faces | OpenCV Haar cascade | `services/addons/faceBlur.py` |
| Signatures | YOLOv8 on onnxruntime, or (document mode) classical blob analysis | `digiSignBlur.py`, `digiSignBlur2.py` |
| Licence plates | YOLOv8 on onnxruntime + Tesseract text check | `numPlateBlur.py` |
| OCR text | Tesseract words matched against `patterns.py` | `ocrBlur.py` |
| Metadata | image is re-saved without EXIF | `removeMetadata.py` |

The obscuring step is `redact_regions()`: it merges all boxes into one boolean mask and fills them opaque black in one pass.

### ONNX inference

- `services/addons/yolo_onnx.py` (`YoloOnnxDetector`) runs a YOLOv8 model with **onnxruntime on the CPU** (`CPUExecutionProvider`). Its letterboxing, per-class non-maximum suppression and box rescaling copy the ultralytics 8.2.88 predictor, so the exported models reproduce the original detections (tests check this against recorded PyTorch output).
- The session loads on the first request, not at import, and is created under a lock so it is safe with threads. Set `ORT_NUM_THREADS` to limit onnxruntime's threads.
- Model paths are resolved relative to the module file, so the app works from any working directory.
- The two runtime models are `services/addons/best.onnx` (signatures) and `services/addons/numPlateDetecModel.onnx` (plates). The original PyTorch weights (`best.pt`, `numPlateDetecModel.pt`) stay in the repo only so the models can be re-exported.
- **PyTorch and ultralytics are not needed to run the app.** They are only used by two scripts, run in a separate training environment (`venv/train`): `scripts/export_onnx.py` (`.pt` to `.onnx`, dynamic shapes, opset 17) and `scripts/make_golden.py` (records reference detections from the PyTorch models into `tests/fixtures/golden_detections.json`; re-run it only if the weights change). A test asserts the runtime modules do not import torch, ultralytics or tensorflow.

### Project layout

```
app.py                       Flask app: routes, error handlers, upload/download handling
services/
  txt.py  img.py  docx.py  pdf.py  others.py     one module per format
  addons/                    detectors, patterns, ONNX runner, model files (.onnx and .pt)
templates/  static/          index, result and error pages; CSS, JS, logo images
scripts/                     export_onnx.py, make_golden.py (training environment only)
tests/                       pytest suite and fixtures (see Testing)
datasets/signature/          signature training data (see Licensing)
AUDIT.md  LOG.md             audit findings; running project log
ner/  api1.py  api2.py  pyredactkit/     side experiments, not part of the web app
```

---

## Setup

Everything below has been done on Windows 11 with Python 3.12.7. The Linux commands are the standard equivalents and have **not** been run for this project.

### 1. Prerequisites

- **Python 3.12.**
- **Git and Git LFS.** The model files (`*.onnx`, `*.pt`) are stored with Git LFS.
- **Tesseract OCR** (needed for the OCR option and the licence-plate text check).
  - Windows: install the [UB Mannheim build](https://github.com/UB-Mannheim/tesseract/wiki) to its default folder, `C:\Program Files\Tesseract-OCR`. The code currently hardcodes that exact path.
  - Linux (Debian/Ubuntu): `sudo apt install tesseract-ocr`. Note the hardcoded Windows path above means OCR and plates will not work on Linux yet (C13).
- **Pandoc** (only for `.odt .html .md .epub .rtf` uploads). `pypandoc` needs the `pandoc` program on your PATH.
  - Windows: installer from [pandoc.org](https://pandoc.org/installing.html), or `winget install JohnMacFarlane.Pandoc`. Check with `pandoc --version` in a new terminal.
  - Linux (Debian/Ubuntu): `sudo apt install pandoc`.

The web app still starts without Tesseract and Pandoc; only the features that call them fail.

### 2. Get the code and the models

```
git lfs install
git clone https://github.com/kar-ish-ma/Redactor
cd Redactor
git lfs pull
```

Check that `services/addons/best.onnx` and `numPlateDetecModel.onnx` are about 12 MB each. If they are only a few hundred bytes, they are still LFS pointer files: run `git lfs pull`.

### 3. Runtime environment (`venv/rt`)

Windows (PowerShell):

```
py -3.12 -m venv venv\rt
venv\rt\Scripts\Activate.ps1
```

Linux/macOS: `python3.12 -m venv venv/rt` then `source venv/rt/bin/activate`.

Then install the runtime packages. **Do not use `requirements.txt`**: it is an unfiltered freeze of a research environment (TensorFlow, PyTorch, nipype and so on) and will not install cleanly. Splitting it into proper runtime and training files is the next planned change. These are the versions the tests were run with:

```
pip install Flask==3.1.3 numpy==2.5.3 opencv-python-headless==4.14.0.94 Pillow==12.3.0 \
    onnxruntime==1.30.0 PyMuPDF==1.28.2 python-docx==1.2.0 pytesseract==0.3.13 \
    scikit-image==0.26.0 pypandoc==1.17 pytest==9.1.1
```

(On Windows PowerShell put it on one line, without the trailing `\`.) `gunicorn` is also installed in the development environment for later Linux hosting, but the app has not been run under it yet.

### 4. Training environment (`venv/train`), optional

Only needed to re-export the ONNX models or regenerate the golden test data. The scripts and one test refer to a `requirements-train.txt` that does not exist yet. The development environment used:

```
py -3.12 -m venv venv\train
venv\train\Scripts\Activate.ps1
pip install torch==2.4.1 torchvision==0.19.1 --index-url https://download.pytorch.org/whl/cpu
pip install ultralytics==8.2.88 onnx onnxslim onnxruntime numpy==1.26.4
python scripts/export_onnx.py      # .pt -> .onnx
python scripts/make_golden.py      # only if the weights changed
```

Both training tools import ultralytics, which is AGPL-licensed (see Licensing).

---

## Running

```
venv\rt\Scripts\python app.py         # Windows
venv/rt/bin/python app.py             # Linux/macOS
```

Open <http://127.0.0.1:5000>. Choose a file, tick the options, and upload.

This uses Flask's development server for local use only. Production serving (gunicorn, Docker) is not set up yet.

### Configuration (environment variables)

| Variable | Default | Effect |
|---|---|---|
| `REDACTOR_DEBUG` | off | `1` turns on Flask's debug mode and its interactive debugger. Local use only; it allows remote code execution if exposed. |
| `REDACTOR_OUTPUT_DIR` | `<system temp>/redactor_outputs` | Where finished files are kept until they expire. |
| `REDACTOR_OUTPUT_TTL` | `900` | Age in seconds after which a finished file is deleted the next time someone uploads. |
| `ORT_NUM_THREADS` | onnxruntime default | Threads used by each onnxruntime session. |

The upload size limit (16 MB) is set in `app.py`.

---

## Testing

```
venv\rt\Scripts\python -m pytest tests          # Windows
venv/rt/bin/python -m pytest tests              # Linux/macOS
```

The project interpreter is `venv/rt`; run the suite from the project root with exactly `venv/rt/Scripts/python.exe -m pytest` (`pytest.ini` sets the test path).

Run it in the runtime environment; the tests do not need PyTorch or a GPU. Currently **102 tests pass and 1 fails.** The failing one is `test_runtime_requirements_exclude_training_frameworks`. It is correct: it checks that `requirements.txt` lists `onnxruntime` and no training packages, and the requirements split has not been done yet.

The 100 tests cover:

- **`test_onnx_detection.py` (12):** the ONNX models reproduce the original PyTorch detections on five signature images, two synthetic car-plate images and a blank page (box overlap at least 0.98, confidence within 0.01). The runtime modules do not import torch, ultralytics or tensorflow. Models load from any working directory. The requirements split (the failing test).
- **`test_upload_isolation.py` (46):**
  - Real two-thread races: same filename and different content, for text and images, downloading both after and during the other request. Each user gets their own content.
  - Originals and work files are not kept anywhere, and `static/uploads` is not a download route.
  - Download ids: only 32-hex ids, no path tricks, no planted files.
  - The extension check happens before anything is written.
  - Odd filenames and text encodings.
  - Docx, text-only PDF, image and "other" (Pandoc stubbed) downloads are redacted, not the original.
  - Expired outputs are purged.
- **`test_image_redaction.py` (8):** every pixel inside every box is the fill colour and nothing outside changes; heavily overlapping and duplicate boxes stay redacted; the redacted area is a single constant value; the image is saved exactly once; boxes partly outside the image are clipped; the old XOR scheme and its key are gone from the code; embedded DOCX images still go through the pipeline.
- **`test_error_states.py` (25):** a forced exception in each format branch returns a 500 error page. Also 400, 404, 405 and 413 (including the real 16 MB limit) use the same page. The error ID appears in both the page and the log with the traceback. The page never shows exception text, paths or filenames, and never says "scan complete". Cleanup still works after a failure.
- **`test_app_hardening.py` (9):** debug mode is off by default, and nothing from an upload reaches stdout or stderr.

**Not covered by any test:** face detection on real faces, real Tesseract OCR and the plate text filter, real Pandoc conversion, PDFs that contain images, any browser behaviour, and performance under load. Tests that need Pandoc use a stand-in.

---

## Licensing

**This section states what is known and what is not. It is not legal advice, and the licensing question is undecided.**

The repository's [`LICENSE`](LICENSE) file is the MIT License, "Copyright (c) 2025 Devesh Singhal". That file does not cover everything the running service depends on:

- **PyMuPDF** (`fitz`), used by `services/pdf.py`, is dual-licensed: GNU AGPL-3.0 or a paid Artifex commercial licence (per the installed package's own metadata).
- **Ultralytics** (YOLOv8) is AGPL-3.0 (with a paid enterprise licence as the alternative). The two YOLO models were trained with it, the two scripts in `scripts/` import it, and `services/addons/yolo_onnx.py` reimplements its pre- and post-processing. The ultralytics package itself is not imported at runtime.
- **The signature dataset** in `datasets/signature/` (489 images and labels, about 60 MB) has a config file that begins "Ultralytics YOLO, AGPL-3.0 license / Signature dataset by Ultralytics". Five of its images were copied into `tests/fixtures/images/`. An older version of this README described the dataset as the author's own labelling work, which contradicts that header; which is correct has to be confirmed.
- `yolov8n.pt` (an Ultralytics pretrained checkpoint) and `bfg-1.15.0.jar` (a history-cleaning tool that I believe is GPL-3.0) are also committed. Nothing in the app uses either.
- The other runtime dependencies checked (OpenCV, python-docx, pypandoc, pytesseract, scikit-image, onnxruntime, Flask) are permissively licensed. Tesseract (Apache-2.0) and Pandoc (GPL) run as separate programs.

**Why the AGPL matters for a public demo.** As I understand it, AGPL-3.0 section 13 says that if you *modify* an AGPL-licensed program and let people use it over a network, you must offer those users the source of your modified version, even if you never hand out a copy. A public web demo counts as network use. Whether using PyMuPDF (or the Ultralytics-derived weights and code) inside this app makes the whole app a combined work that must also be AGPL, and whether weights you trained yourself count as derived from the training software, are questions I could not settle and would not want to guess at. The safe reading is that a public deployment as-is may need to comply with AGPL for the whole project.

**Options** (none chosen yet):
1. Relicense the whole project as AGPL-3.0, publish the source and link to it from the UI. Simple, and compatible with the MIT code already here; it limits how others can reuse the project. Also check whether the current copyright holder has to agree.
2. Stay MIT and remove the AGPL pieces from what is served: replace PyMuPDF with a permissive PDF library, and retrain or replace the detectors with a permissively licensed model and dataset. The most work, and it is unclear the current weights would count as clean.
3. Buy commercial licences from Artifex and Ultralytics. Probably out of scope for a student project.
4. Don't host it. Publish the code and a recorded demo and run it locally, where the network clause does not apply.

Whichever route is taken: correct the copyright line, record third-party licences in a `NOTICE` file, and confirm where the licence-plate model's training data came from (the repository does not say).

---

## Provenance and credits

Carried over from the previous README, with the caveats noted:

- The signature model (`best.pt` and its ONNX export) was described as trained on a self-labelled dataset from <https://github.com/anshikkumartiwari/siginature-detection-blur>. See the dataset licensing note above.
- `services/addons/digiSignBlur2.py` (classical signature detection) is described as adapted, with slight modifications, from <https://github.com/ahmetozlu/signature_extractor>. That project's licence has not been checked here.
- `services/addons/numPlateBlur.py` and its model: the previous README's source was left as a blank placeholder, so where the plate model came from is not recorded.
- `pyredactkit/` looks like vendored third-party code with no licence header; its origin has not been confirmed.

---

## Further reading

- [`AUDIT.md`](AUDIT.md): security, correctness and licensing findings, with evidence, and a prioritised fix list. It was written before the first round of fixes, so some items (upload handling, error pages, debug mode, logging) are already fixed.
- [`LOG.md`](LOG.md): what has been done, in order, and the decisions taken.


## Audit log

Each redaction run writes one JSON line (run id, UTC timestamp, extension, size, enabled options, detection counts, stage durations in ms, success, error id) to the file named by `REDACTOR_AUDIT_LOG`, or to stderr if unset. It never contains document content, matched values or the uploaded filename.
