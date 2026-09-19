# Audit: Redactor (deploy-prep)

Audited 2026-09-19 at commit `5eecfb6` on branch `deploy-prep`, for someone who plans to host this publicly as a portfolio demo.

**Method.** I read every Python file in the Flask app (`app.py`, `services/`, the templates' key sections), plus `ner/`, `api1.py`, `api2.py`, `requirements.txt` and the licence files. I only skimmed `pyredactkit/` and did not read `static/js/`. Then I ran things against a scratch copy of the repo in a temp directory, using `venv/rt` (Python 3.12.7). Nothing in the repo was changed except this file.

**Labels.** VERIFIED means I ran it and saw the behaviour. UNVERIFIED means I only read the code, or the thing needed software this machine lacks (section 4).

**Decisions respected.** `LOG.md` records that image redaction will be permanent, that line endings won't be renormalized, that hosting is a free student deployment, and that the AGPL/MIT question is open. Finding C5 describes the code that still contradicts the permanent-redaction decision. It is not a new proposal.

**Historical note.** An earlier audit (banner only, never saved) predates the ONNX migration. Nothing here is copied from it. Some of its items (model paths, lazy loading, a test suite) are already fixed.

---

## 1. Overview

### What it does
A Flask app (branded "CyberRedact"). The user uploads one file, ticks what to redact, and gets a "security scan report" page with a download link. Supported types:

| Type | What is done |
|---|---|
| `.png .jpg .jpeg` | Detect faces (OpenCV Haar), signatures (ONNX YOLO, or a classical detector for "document" mode), licence plates (ONNX YOLO + Tesseract filter) and OCR text matching regexes. Regions are then "encrypted" in place. Metadata is stripped. |
| `.docx` | Paragraph text goes through regexes. Embedded images go through the image pipeline. |
| `.pdf` | Page text goes through label regexes and is re-typeset onto a new blank PDF. Embedded images go through the image pipeline. |
| `.txt` | Label regexes. |
| `.odt .html .md .epub .rtf` | Pandoc converts to plain text, label regexes are applied, and the result is written back. |

### Stack
Flask 3, OpenCV (Haar cascade), onnxruntime (two YOLOv8 models exported from PyTorch), Tesseract via pytesseract, PyMuPDF (`fitz`), python-docx, scikit-image (classical signature detector), pypandoc. Front end is server-rendered Jinja templates with one JS file and Font Awesome from a CDN.

### Layout
```
app.py                      Flask routes: /, /upload, /download/<name>
services/
  txt.py                    label-based regex redaction (used by .txt, PDF, "others")
  img.py                    image pipeline + the XOR "encrypt_region"
  docx.py  pdf.py  others.py
  addons/
    yolo_onnx.py            onnxruntime YOLOv8 detector (new)
    digiSignBlur.py         signatures, ONNX          digiSignBlur2.py  classical signatures
    numPlateBlur.py         plates, ONNX + Tesseract   faceBlur.py       Haar faces
    ocrBlur.py              Tesseract + patterns.py    patterns.py       10 regex redactors
    direct.py               label + patterns.py (used by DOCX only)
    removeMetadata.py       re-saves image via PIL
templates/  static/         UI (base, index, result)
tests/  scripts/            ONNX parity tests; export + golden scripts
ner/  api1.py  api2.py  pyredactkit/    separate FastAPI/NER entry points, not used by the Flask app
datasets/signature/         489 training/validation images + labels (60 MB, committed)
```

### Data flow (image example)
1. `POST /` or `/upload` receives the file. `secure_filename` sanitises the name.
2. The file is saved to `static/uploads/<original name>` (`app.py:109-110`).
3. `process_image` writes `<name>_no_metadata.<ext>` if the metadata box is ticked. Detectors run on that copy, and each detected box is XOR-scrambled in a chain of intermediate files (`<name>_enc_0`, `_enc_1`, ...). The last file is `<name>_final_output.<ext>` (`img.py:110-185`).
4. The result page links to `/download/<name>_final_output.<ext>`. `download_file` serves anything in `static/uploads/` by name (`app.py:238-246`).
5. Nothing is ever deleted. `docx`, `pdf` and `others` also write temp files and move the result into `static/uploads/` as `redacted_<name>`.

---

## 2. Findings

Critical (C) means it makes a public deployment unsafe, or it defeats the app's purpose. Should-fix (S) means real problems that are not blockers on their own.

### Critical

**C1. The `.txt` "download" is the original, unredacted file. VERIFIED.**
- Where: `app.py:109-110` saves the upload, and `app.py:128` sets `download_url` to `/download/{filename}`, which is that same saved upload.
- What is wrong: the redacted text is computed (`app.py:118`) and then never saved or shown. `templates/result.html` never uses `redacted_text`, `original_text`, `image_name` or `image_path`. In my run the download bytes were identical to the uploaded bytes, including `password: hunter2`.
- Why it matters: a user who redacts a text file and downloads the result gets back exactly what they put in. Nothing on the page says so.
- Fix: write the redacted text to a new server-generated file and link to that. Also render the redacted text and an output preview on the result page, so users can see what happened.

**C2. Uploaded and intermediate files sit in a public static directory and are never deleted. VERIFIED.**
- Where: `app.py:15` sets `UPLOAD_FOLDER = 'static/uploads'`, `app.py:109` saves into it, and `docx.py:15,34,70` and `img.py:112,173-181` write more files there.
- What is wrong: Flask serves `static/` automatically, so `GET /static/uploads/notes.txt` returned the uploaded file (HTTP 200, identical bytes). Nothing deletes anything. After a few uploads the directory held the originals, `*_no_metadata.*`, `*_final_output.*`, and a `<docname>.json` detection log. Anyone who can guess or enumerate a filename can fetch any user's original.
- Why it matters: this is the biggest data-leak risk for a public demo.
- Fix: keep working files outside `static/`. Use a per-request directory from `tempfile.mkdtemp()` or a random ID. Delete the original as soon as processing ends, and delete the output after download or after a short TTL, with a cleanup job as a backstop. Never serve the upload directory as static.

**C3. Simultaneous users overwrite each other, and downloads are guessable. VERIFIED (run sequentially, so the collision is deterministic).**
- Where: `app.py:109` (upload path is just the sanitised filename), `app.py:143,169,190,208` (output names derive from it), `docx.py:34` and `docx.py:70` (images and the JSON log named from the embedded image's basename, e.g. `image1.jpg`, and from the doc name), `img.py:112,173-179`.
- What is wrong: two people upload `scan.png` and both get the link `/download/scan_final_output.png`. After the second upload, the first user's link returned the second user's image (I uploaded a red image, then a green one, then downloaded via the first link and got green). Every DOCX with an embedded image writes the same `image1.jpg`. `/download/<filename>` serves any file in the directory, including originals and half-redacted intermediates, so download URLs are predictable.
- Why it matters: cross-user data leakage and corrupted results, exactly the concurrency failure you want to avoid.
- Fix: give every request a random ID (`uuid4().hex`) and its own working directory. Use random names for outputs. Serve downloads only through that ID, and never accept a raw filename.

**C4. Error paths render the "success" report. VERIFIED.**
- Where: `app.py:224-236` builds an `error_message`, but `templates/result.html:22-25` hardcodes a green "SCAN COMPLETE" badge and never references `error_message`. The route returns HTTP 200.
- What is wrong: uploading a corrupt `.pdf` gave a page saying "SCAN COMPLETE" and "Metadata successfully removed" (`result.html:614`), with the corrupt file left in the upload folder. Non-ASCII filenames (S2) and PDFs with images (C9) hit this same path.
- Why it matters: users believe their file was sanitised when nothing was produced. For a redaction tool this is the worst failure mode.
- Fix: render a distinct error template with a non-200 status (400 or 422 for bad input, 500 otherwise), show a friendly message, log the traceback server-side, and delete the upload.

**C5. Image redaction is reversible XOR scrambling with a hardcoded key. VERIFIED.**
- Where: `services/img.py:15` (`secret_key = "mysecretkey"`), `img.py:44-83` (`encrypt_region`), and the README title and prompt ("Reversible Cryptographic Obfuscation").
- What is wrong: each 16x16 tile is XORed with a keystream seeded from `sha256(key+tile)`. Applying `encrypt_region` again with the same key restored the original image byte for byte in my test. The key is in the source, in a public repo.
- Why it matters: it contradicts the decision that redaction is permanent. Anyone who reads the repo can undo every "redaction" the demo produces.
- Fix: replace the scrambling with an opaque fill (for example `cv2.rectangle(..., -1)` in black) on a single in-memory array. Remove `secret_key` and the per-pixel loops (also see S2). Update README wording to match.

**C6. Overlapping detections cancel each other out. VERIFIED.**
- Where: `img.py:176-181` applies every region in a chain, and `img.py:65-67` seeds each tile's keystream from the tile index only.
- What is wrong: a tile covered by two boxes (a face box plus an OCR box, or the same box found by two detectors) is XORed twice with the same keystream, so it comes out as the original pixels. I confirmed a tile inside two overlapping regions equalled the source exactly.
- Why it matters: the redaction silently fails on exactly the busy areas (IDs, forms) that most need it.
- Fix: this disappears once C5 is fixed with an idempotent fill. Add a regression test with overlapping boxes.

**C7. `debug=True` in the entry point. UNVERIFIED (read-only).**
- Where: `app.py:251`, `app.run(debug=True)`.
- What is wrong: the Werkzeug debugger lets a visitor run arbitrary code if it is reachable and its PIN is obtained or guessed. It also shows source and locals on every unhandled error.
- Why it matters: remote code execution on a public host. Debug mode is also on for anyone who runs `python app.py` in a container.
- Fix: run under gunicorn (already installed in `venv/rt`) and gate debug behind an environment variable that defaults to off.

**C8. Users' document contents are printed to server logs. VERIFIED.**
- Where: `txt.py:4,8` print the full original and redacted text. `app.py:67-111` prints filenames and settings. `ner/ner.py:50` prints entities.
- What is wrong: my `.txt` test printed `password: hunter2` and the phone number to stdout. On a hosted platform, stdout usually goes to a retained log.
- Why it matters: this is precisely the data users hand over to have removed.
- Fix: delete the debug prints. If logging is wanted, log request IDs, sizes, timings and counts, never content or filenames.

**C9. Every PDF that contains an image fails. VERIFIED on the installed PyMuPDF 1.28.2 (pinned 1.24.10 is UNVERIFIED).**
- Where: `services/pdf.py:72-74`, `fitz.Document(processed_img_path).extract_image(0)`.
- What is wrong: opening a PNG as a Document and calling `extract_image` raises an `AssertionError` with an empty message. The wrapper (`pdf.py:96`) turns it into `RuntimeError("Error processing PDF: ")`, which C4 then shows as "SCAN COMPLETE". Separately, `page.get_image_rects(xref)[0]` (`pdf.py:73`) would raise `IndexError` for an image that is not drawn on the page (UNVERIFIED: I did not run that case).
- Why it matters: the PDF path works only for text-only PDFs, and fails invisibly (C4).
- Fix: insert the processed file's bytes directly, `redacted_page.insert_image(rect, filename=path)`. Guard against an empty rect list.

**C10. Unlabelled personal data survives in text, PDF and "other" files. VERIFIED.**
- Where: `services/txt.py:12-32` only matches `label: value` shapes. `patterns.py` (phone, Aadhaar, PAN, cards, email, IFSC...) is never called by `txt.py`, so `.txt`, PDF and the `others` types skip it. Only DOCX (`direct.py`) and OCR use it.
- What is wrong: with `redact_text`, "My phone is 9876543210", "Aadhaar 1234 5678 9012", "PAN ABCDE1234F" and "card 4111 1111 1111 1111" all came back unchanged. `email me at bob@example.com` was the only free-text hit, because the `email:?` label pattern accidentally matched.
- Why it matters: the report says the file is secure, but standard identifiers are still in the output.
- Fix: run one shared pipeline (labels then patterns) for every text path, and add tests with unlabelled samples.

**C11. DOCX redaction skips tables, headers, footers and document properties. VERIFIED.**
- Where: `services/docx.py:20-26` iterates only `doc.paragraphs`, and the `redact_meta` flag is never used for DOCX.
- What is wrong: in my test document, `Password: intable`, `email: cell@x.com`, `Password: inheader` and `Address: infooter` all survived. `core.xml` still contained the author "Alice Smith", the title and `last_modified_by`, even with `redact_meta=True`.
- Why it matters: personal data leaks through the parts that are easiest to forget, including the author's name.
- Fix: walk tables (recursively), headers, footers, and text boxes and footnotes if present. Clear or blank `core_properties` when the metadata box is ticked.

**C12. OCR redaction marks every word, not just sensitive ones. VERIFIED with a mocked Tesseract (the real one is not installed).**
- Where: `ocrBlur.py:31-36`. `redact_patterns` returns a tuple `(text, count)` (`patterns.py:50`), and the code compares the tuple to the original string, so `redacted_word != word` is always true.
- What is wrong: with fake OCR output of four words, all four were boxed, while only the phone number should have been.
- Why it matters: with OCR ticked, whole pages get blanked, and the user cannot tell what was actually sensitive. Combined with C6 it can also un-redact overlapping areas.
- Fix: unpack the tuple and use the count (`_, n = redact_patterns(word); if n:`). Add a test.

**C13. Tesseract path is hardcoded to Windows. UNVERIFIED (Tesseract not installed).**
- Where: `numPlateBlur.py:11`, `r"C:\Program Files\Tesseract-OCR\tesseract.exe"`.
- What is wrong: this assignment is unconditional, and on Linux it points at a file that does not exist, so plate detection (which calls Tesseract to filter results) and, by extension, the OCR path fail. The path also overrides any correct `PATH` setup.
- Why it matters: the Docker or free-tier host is Linux.
- Fix: leave `tesseract_cmd` unset, or read it from an environment variable, and install `tesseract-ocr` in the image.

### Should fix

**S1. `requirements.txt` cannot be installed for the Flask app. UNVERIFIED (not attempted), except where noted.**
- Where: `requirements.txt:19,64,81,102-104`.
- What is wrong: it is a full `pip freeze` of a research environment. It includes TensorFlow, Keras, Torch, Ultralytics, nipype, spaCy and matplotlib, none of which the runtime needs. `tensorflow-intel` is, I believe, Windows-only. It lists both `docx==0.2.4` and `python-docx`, which both install a `docx` package. The `pathlib==1.0.1` backport shadows the standard library. FastAPI and transformers are imported by the side entry points but not listed. `onnxruntime` is missing, which is why the one test fails.
- Also: the versions installed in `venv/rt` differ from the pins (PyMuPDF 1.28.2 vs 1.24.10, NumPy 2.5.3 vs 1.26.4, Flask 3.1.3 vs 3.0.3). So my tests ran on different versions from the ones the file pins, and the PDF result in C9 could differ on the pinned version.
- Fix: this is the already-planned split. Runtime needs roughly Flask, gunicorn, opencv-python-headless, numpy, Pillow, onnxruntime, PyMuPDF, python-docx, pytesseract, scikit-image and pypandoc. Move training packages to `requirements-train.txt`. Pin what `venv/rt` actually runs, once tested.

**S2. Upload validation and resource limits are thin. Partly VERIFIED.**
- Where: `app.py:91-92`, `app.py:16`, `img.py:44-83`, `removeMetadata.py:7`.
- What is wrong:
  - The type is chosen from the file extension only, with no content check (UNVERIFIED).
  - `secure_filename` strips non-ASCII characters, so `报告.txt` becomes `txt`, which has no extension, and the file is processed as an unsupported type and fails (VERIFIED). `???.png` fails the same way (VERIFIED). Both hit C4.
  - `encrypt_region` is a pure-Python per-pixel loop at about 11.5 µs per pixel (VERIFIED), so a full 1600x1200 image would take roughly 20 s.
  - `remove_metadata` builds `list(image.getdata())`, which uses a lot of memory on big images (UNVERIFIED).
  - The 16 MB cap limits file size, not pixel dimensions, so a small PNG can decompress to a huge image (UNVERIFIED).
  - There is no rate limit and no processing timeout.
- Fix: derive the type from server-side inspection (Pillow, `fitz`, zip signature). Use a random stored filename and keep the original only for display. Set `Image.MAX_IMAGE_PIXELS` and reject oversized images. Fill regions with vectorised NumPy slicing. Add rate limiting and a request timeout at the gunicorn or proxy layer.

**S3. "Other" formats produce broken files. VERIFIED with a mocked Pandoc (real Pandoc not installed).**
- Where: `services/others.py:24-88`.
- What is wrong: the redacted plain text is written into a file whose name ends in `.odt`, `.epub`, `.rtf` or `.html`. My run showed the bytes are plain text (`b'[REDACTED]\nhello'`), with no ZIP signature, so ODT and EPUB are invalid and RTF/HTML are not real documents. `.doc`, `.xlsx`, `.csv` and other types are rejected with an error (which shows as C4).
- Fix: either convert back with Pandoc to the same format, or return `.txt` and label it honestly. Restrict the upload form to supported types.

**S4. The PDF path flattens the document. VERIFIED (partly by reading).**
- Where: `pdf.py:33-40`.
- What is wrong: all of a page's text is written as one block at (72, 72), 12 pt Helvetica. Fonts, columns, tables and vector graphics are lost. Redaction is by label only (C10). Scanned PDFs get OCR redaction only through the image path, which is broken by C9. On the good side, the new document has no metadata, and the original page content is not carried over (VERIFIED: the author and title were gone).
- Fix: for text PDFs, search for the sensitive strings on the original page and use `page.add_redact_annot` plus `page.apply_redactions()`, which preserves layout and truly removes the underlying text.

**S5. DOCX editing loses formatting and uses a private API. VERIFIED (formatting).**
- Where: `docx.py:25-26` (`para.clear()` then `add_run`), `docx.py:62` (`rel.target_part._blob`).
- What is wrong: after redaction, a bold 20 pt run came back with no formatting (`bold: None`). Every paragraph, redacted or not, is rewritten this way. `_blob` is a private attribute that may change between python-docx versions.
- Fix: only rewrite paragraphs that changed, and edit run text in place. Prefer a public way to replace image parts, or rebuild the package.

**S6. Temporary files leak on the server. Partly VERIFIED.**
- Where: `docx.py:65`, `pdf.py:49,80`, `others.py:32-86` (all `delete=False`), plus the intermediates in `img.py`.
- What is wrong: my test runs left files in the system temp directory and the upload folder. Nothing cleans them up. On a small free-tier disk this fills up.
- Fix: use `TemporaryDirectory()` per request, and clean up in a `finally`.

**S7. Regex quality problems in the label and pattern sets. VERIFIED.**
- Where: `txt.py:14-27`, `patterns.py`, `direct.py`.
- What is wrong:
  - `(name:?\s*)(.*)` also matches inside other words. `username: alice99` became `user[REDACTED]`, `filename: report.pdf` became `file[REDACTED]`, and "The company name is Acme" became "The company [REDACTED]".
  - `txt.py` deletes the label as well as the value (`Password: hunter2` becomes `[REDACTED]`), whereas `direct.py` keeps it. Two similar pattern sets exist and disagree.
  - The credit-card pattern matched "2024 01 15 10 30 45 12345" in an invoice line and swallowed the following space.
  - The UPI pattern matches any `x@y`, and the passport pattern matches any letter plus seven digits (`A1234567` in "part A1234567").
  - PAN matching is case-sensitive.
- Checked and fine: I tried catastrophic-backtracking inputs (100k-character strings, long digit and space runs). All finished in under 0.3 s, so ReDoS is not a concern here.
- Fix: add word boundaries and anchors to the label patterns, consolidate to one pattern set, and add a table-driven test file with positive and negative cases.

**S8. The UI claims things that are not true. VERIFIED (by reading and by output).**
- Where: `templates/base.html:44` ("AES-256 Encryption"), `base.html:50` ("ENCRYPTED CONNECTION ACTIVE"), `result.html:277` ("All security models loaded successfully"), `result.html:614` ("Metadata successfully removed"), `app.py:50` (`success_rate: 100` always), `app.py:104` (`security_level` is read and never used), `img.py:165-170` (the NSFW option does nothing).
- Why it matters: this is a security tool. The image step is not AES (see C5), the connection status is decorative, and the success page appears on failure (C4). Reviewers of a portfolio piece will notice.
- Fix: remove or replace these strings with values that are computed, and hide the NSFW option until it is implemented.

**S9. The "remove metadata" checkbox has no effect on images. VERIFIED.**
- Where: `img.py:111-115`.
- What is wrong: my JPEG with author and camera EXIF came out with empty EXIF in both cases I tried (flag off, with and without a detection) because `cv2.imwrite` and `Image.fromarray` drop EXIF anyway. So metadata is always removed, and the checkbox is meaningless. It is harmless, but it hides the real gap in DOCX (C11).
- Fix: either always strip metadata and drop the option for images, or make the option honest.

**S10. Face and OCR detection quality is unproven. UNVERIFIED.**
- Where: `faceBlur.py:7-10`, `numPlateBlur.py`.
- What is wrong: the Haar cascade only finds frontal faces and I had no face image to test. Tesseract-based OCR and the plate filter (`has_large_text`, which skips plates with more than 20 OCR characters) could not be run. The ONNX tests cover signatures and plates on synthetic images only, and none of the tests cover faces or OCR. Also, `digiSignBlur2.py` triggers a scikit-image deprecation warning (`remove_small_objects` given a float), which may become an error in a later release.
- Fix: add a small set of real, freely licensed face images to the tests, and run the OCR paths on a machine with Tesseract. Consider a DNN face detector later. Cast the size argument to `int`.

**S11. Side entry points are unsafe, unlisted and unused. UNVERIFIED (FastAPI, transformers and the model are not installed).**
- Where: `api1.py`, `api2.py`, `ner/ner.py`, `pyredactkit/`.
- What is wrong:
  - Both APIs build `in_path` from the raw `file.filename` (`api1.py:29`, `api2.py:22`), so a filename with `../` can write outside the upload directory.
  - `api2.py:23` names the output without the unique ID, so simultaneous uploads collide.
  - `api1.py:37-38` returns HTTP 200 with an error body.
  - `ner/ner.py:2-7` downloads and loads a BERT model on import.
  - `ner/ner.py:52` uses `chunk.replace(ent['word'], ...)`, which can also replace substrings inside other words.
  - Neither `fastapi` nor `transformers` is in `requirements.txt`.
  - `pyredactkit/` is vendored third-party code with no licence header that I could find.
- Fix: keep these out of the deployed image, and either delete them or move them under a clearly-marked `experimental/` folder.

**S12. Repo hygiene. VERIFIED.**
- Where: `datasets/` (980 files, 60 MB), `bfg-1.15.0.jar` (14.7 MB), `yolov8n.pt` (unused), `.claude/settings.local.json`, `README.md`.
- What is wrong: the dataset, a history-cleaning tool and an unreferenced model are all committed; `.git` is 91 MB. `README.md` line 52 contains a stray `=======` merge marker, and the top of the README is a pasted prompt for generating a flowchart, not documentation. `.claude/settings.local.json` is a personal tool setting that got committed.
- Fix: decide what belongs in the public repo (see section 3 for the dataset), untrack the rest, and rewrite the README with real setup, run and deployment notes.

**S13. Test coverage is narrow. VERIFIED.**
- Where: `tests/`.
- What is wrong: there are 12 tests, all about ONNX detection parity and dependency hygiene. Nothing covers routes, redaction output, download behaviour, error handling, concurrent uploads, or any C-finding above. I re-ran the suite: 11 passed, 1 failed (the expected requirements-split test).
- Fix: after each C-fix, add a route-level test with Flask's test client (the scripts I used here are a starting point).

**S14. Minor web hardening. UNVERIFIED (read-only).**
- Where: `templates/base.html:8`, `app.py` overall.
- What is wrong: Font Awesome loads from a CDN without an integrity hash. There are no security headers, no CSRF protection on the upload form (low impact, since the app has no accounts or sessions), and no request logging aside from the prints in C8. `image_path` (the server's filesystem path) is passed into the template at `app.py:159`, though the template ignores it.
- Fix: add basic headers (`X-Content-Type-Options`, a CSP), pin the CDN asset with SRI or self-host it, and stop passing filesystem paths to templates.

---

## 3. Licensing (please verify the legal side yourself)

I am not a lawyer. This section lists facts I could confirm from the repo and installed packages, plus my understanding of the licences, with the uncertain parts flagged.

### Facts confirmed from the repo
- `LICENSE` is MIT, "Copyright (c) 2025 Devesh Singhal". **Flag:** that is a different name from the git author on this project. Check whether you are entitled to relicense or add to that copyright.
- `datasets/signature/signature.yaml` begins "Ultralytics YOLO, AGPL-3.0 license / Signature dataset by Ultralytics". That dataset is committed in full: 489 images plus labels (353 + 136 images), about 60 MB, under an MIT repo. `tests/fixtures/images/` holds five of them (`img-122.jpg`, `img-110.jpg`, `img-146.jpg`, `img-165.jpg`, `Frame_108.jpg`).
- `services/addons/best.pt` and `numPlateDetecModel.pt` were trained with Ultralytics (your statement). `yolov8n.pt` at the repo root is an Ultralytics pretrained checkpoint, and no code references it. The `.onnx` files are exports of those weights made with the Ultralytics exporter (`scripts/export_onnx.py`).
- The runtime no longer imports `ultralytics`, `torch` or `tensorflow` (an automated test checks this). But `services/addons/yolo_onnx.py`'s docstring says its pre- and post-processing "mirror the ultralytics 8.2.88 PyTorch predictor" (letterbox, per-class NMS, box rescaling).
- **Not on your list:** `services/pdf.py` imports PyMuPDF. The installed package metadata says "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License". So the AGPL question applies even if the Ultralytics questions are resolved.
- Other runtime dependencies I checked are permissive: OpenCV (Apache-2.0), python-docx (MIT), pypandoc (MIT), pytesseract (Apache-2.0), scikit-image (BSD-3), onnxruntime (MIT), Flask (BSD-3), gunicorn (MIT). Tesseract and Pandoc are separate programs invoked as tools (Tesseract is Apache-2.0; Pandoc is GPL, run as a subprocess; **I am unsure whether that raises any issue**).
- `bfg-1.15.0.jar` is committed. I believe BFG Repo-Cleaner is GPL-3.0, but I have not confirmed this.
- `pyredactkit/` looks like vendored third-party code with no licence header. I did not confirm its origin or licence.

### What the AGPL network-use clause means for a public demo
My understanding (please confirm with the licence text and someone qualified):
- AGPL-3.0 is GPL-3.0 plus section 13. Section 13 says that if you **modify** an AGPL-licensed program and let users interact with it **remotely over a network**, you must offer those users the Corresponding Source of your modified version. A public web demo counts as remote interaction, even if you never distribute a copy.
- Section 13 is triggered by modification. Running an unmodified AGPL program on a server does not by itself require you to publish anything. Whether wrapping a library in your own app counts as "modifying the Program", or as creating a combined work that must itself be AGPL, is the part lawyers disagree about. I am not sure where the line is.
- PyMuPDF is the clearest case: your app links to it directly and serves its output to network users. If your code is treated as a covered work together with PyMuPDF, then serving it publicly means offering your source under AGPL-compatible terms to those users.
- For the Ultralytics-trained weights, I am unsure. Ultralytics says its models and weights are AGPL-3.0 (with a paid enterprise licence as the alternative). Whether weights you trained yourself are a derivative work of that code, and whether a from-scratch ONNX runner that mimics its pre/post-processing is derived from it, are legally unsettled. I would treat the risk as real but not certain.
- The dataset is separate. Its stated licence is AGPL-3.0, so redistributing the 489 images in your repository is subject to those terms, and it is only the *training data*, not the app.
- None of this makes an MIT `LICENSE` file "wrong" for your own new code. The problem is that MIT does not cover the AGPL parts, and the combined public service may need to comply with the stricter licence.

### Your options
1. **Relicense the whole project as AGPL-3.0 and publish the source.** Simplest and cleanest. MIT-licensed code can be included in an AGPL project. Add a visible "Source code" link in the UI (that satisfies section 13's "offer the source") and keep the licence notices for third-party parts. This fits a portfolio demo well. Downside: it limits how others can reuse the code. Also confirm whether you can relicense given the copyright line in `LICENSE`.
2. **Keep MIT and remove the AGPL pieces from what is served.** This means replacing PyMuPDF (for example with `pypdf` plus `pdfplumber` or `pypdfium2`, which are permissively licensed, though PDF redaction features differ), and either retraining the detectors with a permissively licensed model and dataset, or dropping ML detectors from the hosted build. Largest effort, and I am unsure that the current weights would be treated as clean even with ultralytics gone.
3. **Buy commercial licences** (Artifex for PyMuPDF, Ultralytics Enterprise). Removes the copyleft issue but costs money, which probably rules it out for a student demo.
4. **Do not host publicly.** Publish the code and a recorded demo, and let people run it locally. AGPL section 13 does not apply to private local use.
5. **Hybrid:** host under AGPL (option 1) but stop committing the Ultralytics dataset and `yolov8n.pt` (S12), and keep only what you need. Reasonable if you want to reduce clutter and third-party exposure.

Whichever you choose: fix the copyright line, record third-party licences in a `NOTICE` or `THIRD_PARTY.md`, and check the number-plate model's training data (I could not find where it came from). The signature test images are also photographs or scans that may contain real signatures. The plate fixtures are synthetic.

---

## 4. What could not run on this machine

| Not checked | Why | What it hides |
|---|---|---|
| Tesseract OCR (`ocrBlur.py`, plate filter in `numPlateBlur.py`) | Not installed: `tesseract` is not on PATH and `C:\Program Files\Tesseract-OCR\tesseract.exe` does not exist. | C12 was proven only with a mocked `image_to_data`. I never saw real OCR output or the plate-OCR filter run. C13 is inferred from the code. |
| Pandoc (`others.py`) | Not installed. | S3 was shown with a mocked `pypandoc.convert_file`. Real conversion, and what happens for unusual files, were not tested. |
| FastAPI entry points (`api1.py`, `api2.py`) | `fastapi`, `uvicorn` and `pydantic` are not in `venv/rt`. | S11 is read-only. |
| NER (`ner/ner.py`) | `transformers` is not installed and the model would need a download. | Not run. |
| Face detection on real faces | No face images in the repo and no network access used. | Haar detection quality (S10) is untested. Only the no-face case ran. |
| The pinned dependency versions | `venv/rt` has newer versions than `requirements.txt`. I did not install into it. | C9 is confirmed only on PyMuPDF 1.28.2. |
| A real concurrent load | I ran uploads one after another in one process rather than in parallel threads. | C3's collision is deterministic and follows from the code, but I did not measure races, memory or throughput under load. |
| A Linux container or gunicorn | Not built or run. | Path handling, LFS files inside a build, and gunicorn worker behaviour are untested. |
| Browser behaviour | I used Flask's test client, not a browser. | JavaScript in `static/js/cyber-effects.js` and the actual rendering were not tested. |
| Very large or hostile files | I did not create decompression-bomb images. | The parts of S2 marked UNVERIFIED. |

All scratch scripts and copies lived in a temp directory outside the repo. The real repo working tree was clean before and after (checked with `git status`).

---

## 5. Prioritised action list (for hosting this publicly)

Sizes are rough: S is up to about an hour, M is about half a day, L is a day or more.

**Before anything is public (blockers)**
1. **C2, C3, C1: rebuild file handling.** Random per-request working directory outside `static/`, random output names, downloads by ID only, delete originals immediately and outputs after a short TTL, write real redacted output for `.txt`. (M)
2. **C4: real error page.** Non-200 status, no "SCAN COMPLETE" on failure, delete the upload. (S)
3. **C7 and C8: turn off debug and remove content logging.** Gunicorn entry point, debug behind an env var, delete every `print` of user text or filenames. (S)
4. **C5 and C6: opaque fill instead of XOR.** Also removes the hardcoded key and the slow loop (S2). Add a test that overlapping boxes stay redacted and that the result is not invertible. (S to M)
5. **Decide the licence (section 3).** This gates the rest of the public-release work. (S to decide, M to carry out)

**Redaction that actually works**
6. **C10, C11, C12: fix the text and DOCX paths.** One shared regex pipeline for every text path, tables/headers/footers/properties in DOCX, and the OCR tuple bug. (M)
7. **C9: PDF images.** Insert the processed image directly and guard `get_image_rects`. Then consider layout-preserving redaction (S4). (S for C9, L for S4)
8. **C13: Tesseract.** Stop hardcoding the path and install Tesseract in the image, then run the OCR and plate tests for real. (S)

**Deployment and hygiene**
9. **S1: split the requirements** (already planned). This also fixes the one failing test. Then add `Dockerfile`, `.dockerignore` (LF, see `.gitattributes`) and `DEPLOY.md`. (M)
10. **S2: input validation and limits.** Server-side type checks, pixel-count limit, timeouts, rate limiting, safe handling of non-ASCII filenames. (M)
11. **S8, S9: make the UI honest.** Replace the false claims, hide the NSFW option, and fix or drop the metadata checkbox. (S)
12. **S13: route-level tests for each C-fix.** (M)
13. **S6, S7, S3, S5: cleanups.** Temp-file cleanup, regex boundaries and one pattern set, honest output format for "other" files, DOCX run formatting. (M)
14. **S11, S12, S14: repo tidy-up.** Remove or quarantine `api1.py`, `api2.py`, `ner/`, `pyredactkit/`, the dataset, the jar and the unused checkpoint. Fix the README. Minor web hardening. (M)
15. **S10: detection quality.** Real face and OCR test images, and a decision on the face detector. (M to L)

Suggested order if time is short: 1, 2, 3, 4, 5, then 6 to 9, then the rest.
