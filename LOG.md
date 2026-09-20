# Project log

Running record of work on Redactor. Newest first. Built from `git log` and the diffs on `deploy-prep`.

## Current state

**Branch:** `deploy-prep` (based on `main`). Nothing pushed yet; all commits below are local.

**What works**
- Signature and licence-plate detection run on onnxruntime, with no torch or ultralytics import in the runtime modules.
- The ONNX models reproduce the original PyTorch detections on the recorded fixtures (IoU >= 0.98, confidence within 0.01).
- Model paths are relative to the module file, so detection works from any working directory. Sessions load lazily on first use.
- 11 of 12 tests pass, run with `venv/rt`.

**Known broken**
- `tests/test_onnx_detection.py::test_runtime_requirements_exclude_training_frameworks` fails. `requirements.txt` does not list `onnxruntime` and still lists training packages (torch, ultralytics, tensorflow). `requirements-train.txt` does not exist yet. The test is correct; the requirements split has not been done.
- No `Dockerfile`, CI workflow or `DEPLOY.md` yet.
- `AUDIT.md` (2026-09-19) lists 13 critical and 14 should-fix findings. The worst: `.txt` downloads return the original file, uploads are served from `static/uploads/` and never deleted, concurrent users overwrite each other, errors show a "SCAN COMPLETE" page, and image redaction is still reversible XOR.

**Next**
1. Split `requirements.txt` into runtime (with `onnxruntime`) and `requirements-train.txt`, which makes the failing test pass.
2. Add `Dockerfile`, `.dockerignore`, CI and `DEPLOY.md`. The line-ending rules already force LF for these.
3. Work through `AUDIT.md` in the order of its section 5 (file handling, error page, debug and logging, opaque fill for images, licence decision first).
4. Check the licence of the signature dataset copied into the test fixtures before the repo goes public.
5. Note that `numPlateBlur.py` still sets a hard-coded Windows Tesseract path, which will not work in a Linux container.

## Log

### 2026-09-20 — README rewrite
Commit: `e549e7c`

- Replaced the old README: lines 1-51 were a pasted image-generation prompt, line 52 a merge-conflict marker, and it listed files that no longer exist (`address.py`, `nsfwBlur.py`, `placeholder.py`), had empty image links and no setup steps.
- New README: description, Features split into Working and Known limitations, architecture (request flow, image pipeline, ONNX inference), setup (Python 3.12, `venv/rt` vs `venv/train`, Git LFS, Tesseract and Pandoc for Windows and Linux), running and environment variables, a testing section, licensing and provenance. A marked TODO holds the place of a screenshot or demo GIF; no badges.
- Written against the code as of `7aad15f`: the fixes in `21747c7`, `0cce86e`, `7f334a8` and `7aad15f` (debug and logging, upload isolation, error page) are described as working; C5/C6 (reversible XOR, overlapping regions cancel), C9-C13, S3, S4, S8 and others are listed as open with their AUDIT codes.
- Deliberately not claimed: AES-256, GDPR, HIPAA, encrypted connection, accuracy figures. The README says the footer badges in the UI are untrue instead of repeating them.
- Found while checking the README's claims: output expiry is lazy. Old outputs are only purged when someone uploads, and `/download/<id>` does not check age, so a finished file can outlive the 15-minute TTL on a quiet server. Documented in the README, not fixed, not in `AUDIT.md`.
- Open: `deploy-prep` is not on the remote (only `main`), so the clone steps use the default branch. The setup section lists packages by hand because `requirements.txt` is unusable (S1). Linux commands were not run. Provenance notes are carried over from the old README unverified (licence of `signature_extractor`, origin of the plate model, and the dataset header contradicting the "self-labelled" claim). The README must be updated when the image fill (item 4) lands.
- `LOG.md`'s Current state and entries for the fixes above are still to be written when the fix batch is finished.

### 2026-09-19 — Full audit
Commit: `6d01d0a` (`AUDIT.md`)

- Read the Flask app and services, then ran scratch scripts against a copy of the repo in a temp directory (nothing in the repo was touched). Tests re-run: 11 pass, 1 fails (the known requirements split).
- Verified by running: `.txt` download is the unredacted upload; uploads are reachable at `/static/uploads/<name>` and never deleted; two uploads named `scan.png` collide (first user's link returns the second user's image); a corrupt PDF gets the "SCAN COMPLETE" page; XOR redaction is undone by re-applying the hardcoded key, and overlapping regions cancel; every PDF with an image fails on PyMuPDF 1.28.2; unlabelled phone, Aadhaar, PAN and card numbers survive in `.txt`/PDF; DOCX tables, headers, footers and author properties are not redacted; `ocrBlur.py` boxes every word (tuple compared to string); PII is printed to stdout.
- Licensing section flags that PyMuPDF is AGPL-3.0 (not previously on the list), the committed dataset's own header says AGPL-3.0, and the `LICENSE` copyright holder is someone else. Legal side left for the owner to verify.
- Could not run: Tesseract, Pandoc, FastAPI/NER entry points, real face images, Linux/gunicorn, parallel load. See `AUDIT.md` section 4.
- Nothing fixed yet. Decisions were respected: no renormalizing, no reversible scheme, hosting target unchanged, licence still open.

### 2026-09-19 — Line-ending rules
Commits: `15dceda`, `20954d6`

- `15dceda`: `.gitattributes` now starts with `* text=auto` and marks common binaries (`*.png`, `*.jpg`, `*.jpeg`, `*.gif`, `*.ico`, `*.pdf`, `*.docx`, `*.jar`, `*.zip`, `*.pt`, `*.onnx`) as binary. The LFS lines come after, so they override the binary defaults.
- `20954d6`: forces LF for `*.sh`, `Dockerfile`, `*.dockerignore`, `.dockerignore` and `entrypoint*`, so files that run in a Linux container cannot pick up CRLF from this Windows machine (`core.autocrlf=true`).
- Why: CRLF warnings on every commit, and a future entrypoint with CRLF would fail in a container.
- Checked: only `api1.py` and `api2.py` are committed with CRLF; Python tolerates that, and nothing references them. Everything else is LF in the index.
- Decided against: renormalizing existing files (see Decisions).
- Open: LF-in-working-copy warnings may still appear on this machine, because `autocrlf=true` warns on any LF file. Adding `eol=lf` to the `*` rule would stop it; not done.

### 2026-09-19 — ONNX detection tests and golden fixtures
Commit: `85322e9`

- Added `tests/test_onnx_detection.py`, `tests/conftest.py` and `tests/fixtures/` (golden detections JSON, five signature images, two synthetic car-plate images, one blank page).
- Golden output was recorded from the original `.pt` models with ultralytics 8.2.88 by `scripts/make_golden.py`. Tests compare ONNX output within IoU 0.98, confidence 0.01 and 2 px.
- Also checks that the runtime modules do not import torch, ultralytics or tensorflow, that models load from any working directory, and that the requirements files are split correctly.
- Result: 11 pass, 1 fails (the requirements split; see Current state).
- Open: the signature fixtures come from the dataset in `datasets/signature`; confirm its licence before publishing. The plate fixtures are synthetic, so no real vehicle or plate is involved.

### 2026-09-19 — Detector switch to onnxruntime
Commit: `91ed914`

- `digiSignBlur.py` and `numPlateBlur.py` no longer use ultralytics `YOLO`. Both use `YoloOnnxDetector` with `best.onnx` and `numPlateDetecModel.onnx`.
- Model paths are now relative to the file (previously `services\addons\...` relative to the working directory), and the plate model is no longer loaded at import time.
- `detect_signatures` lost its `model_path` argument. Checked every caller with grep: `services/img.py` passes only a path, so nothing broke.
- Added `detect_plate_boxes()` (boxes before the OCR filter) and the `signature_detector()` / `plate_detector()` accessors. `detect_license_plates` output is unchanged: `(x, y, w, h)` boxes, skipping plates with more than 20 characters of OCR text.
- Open: `digiSignBlur2.py` (`detect_signatures_doc`) and `faceBlur.py` were not touched or reviewed in this change.

### 2026-09-19 — onnxruntime detector, ONNX models and scripts
Commit: `079f902`

- Added `services/addons/yolo_onnx.py`: a YOLOv8 detector on onnxruntime whose letterbox, per-class NMS and box rescaling mirror the ultralytics 8.2.88 predictor, so exported models reproduce the `.pt` detections. Thread-safe lazy session; `ORT_NUM_THREADS` sets the thread count.
- Added the exported `best.onnx` and `numPlateDetecModel.onnx` (stored in LFS).
- Added `scripts/export_onnx.py` (dynamic shapes, opset 17, simplify) and `scripts/make_golden.py`. Both run in the training environment.
- Why: drop torch and tensorflow from the runtime so the app fits a small free-tier container.
- Open: `requirements-train.txt` is referenced by the scripts and tests but does not exist yet.

### 2026-09-19 — .gitignore and LFS setup
Commit: `a637320`

- `.gitignore` gained `.venv/` and `out/`. `venv/`, `static/uploads/` and `__pycache__/` were already covered.
- `.gitattributes` gained `*.onnx` and `services/addons/*.onnx` for Git LFS, matching the existing `.pt` rules.
- The two local virtualenvs are `venv/rt` (runtime) and `venv/train` (training), both Python 3.12.7. They were briefly mistaken for `tests/rt` and `tests/train`.

### 2026-07-15 to 2026-07-16 — Earlier fixes (before the ONNX work)
Commits: `ba72258`, `9381492`, `6a926fb`, `6bdc6a7`, `8792df3`

- `.txt` upload crash fixed: `redact_text()` now accepts a plain `str`.
- Broken `ner` package import fixed by re-exporting `redact_file`.
- `process_pdf_file()` now passes redaction flags into `process_image()`.
- `redact_text()` callers in `pdf.py` and `others.py` aligned with its `str` contract.
- `8792df3` ("updated services.py") was a broad cleanup touching `app.py`, `pdf.py`, `img.py`, `others.py`, `docx.py` and `patterns.py`, and removing `address.py` and `nsfwBlur.py`. It also committed `.claude/settings.local.json`.

## Decisions

- **Image redaction is permanent.** Redacted regions are destroyed, not obscured. No reversible XOR-style scheme.
- **Line endings are not being renormalized.** `core.autocrlf` is true on this Windows machine and some files are committed with CRLF. Existing files stay as they are. The only rules added are `* text=auto`, the binary markers, and forced LF for files that run in Linux containers.
- **Hosting target is a free student deployment.** This drives the small-runtime goal: onnxruntime instead of torch, and a lean container.
- **Licence is undecided (AGPL vs MIT).** Open question. Resolve it before publishing, and check the dependencies and datasets it interacts with.
