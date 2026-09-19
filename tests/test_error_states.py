"""Regression tests for AUDIT.md C4: a failure must never render the success report.

Every failure path has to return a non-2xx status and the shared error page, which shows a
generic message plus a short error id and nothing else: no exception text, no filesystem
path, no uploaded filename. The full traceback goes to the log under the same id.
"""
import io
import logging
import re

import pytest

from conftest import files_under, upload

ERROR_ID = re.compile(r'id="error-id"[^>]*>\s*([0-9a-f]{8})\s*<')
PATHISH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\|/tmp/|/var/|/home/|redactor_|\.py\b|Traceback|site-packages")
SECRET_MESSAGE = r"boom: C:\Users\victim\secret_notes.txt contains hunter2"


def assert_error_page(resp, status):
    body = resp.get_data(as_text=True)
    assert resp.status_code == status, (resp.status_code, body[:300])
    assert 'id="error-page"' in body, "response is not the shared error template"
    assert "SCAN COMPLETE" not in body
    assert "status-secure" not in body
    assert "Metadata successfully removed" not in body
    assert not PATHISH.search(body), PATHISH.search(body).group(0)
    return body


def stub_failure(monkeypatch, name):
    import app as app_module

    def boom(*args, **kwargs):
        raise RuntimeError(SECRET_MESSAGE)

    monkeypatch.setattr(app_module, name, boom)


# ------------------------------------------------ 500: processing failures, one per format branch

BRANCHES = [
    ("redact_text", "notes.txt", b"note x\n"),
    ("process_image", "photo.png", b"\x89PNG stub"),
    ("process_docx_file", "report.docx", b"docx stub"),
    ("process_pdf_file", "report.pdf", b"%PDF stub"),
    ("process_other_file", "readme.md", b"# md stub"),
    ("publish_output", "notes.txt", b"note x\n"),
]


@pytest.mark.parametrize("target,filename,data", BRANCHES, ids=[b[0] for b in BRANCHES])
def test_forced_exception_returns_500_error_page_without_leaks(env, monkeypatch, caplog, target, filename, data):
    stub_failure(monkeypatch, target)
    with caplog.at_level(logging.ERROR):
        resp = upload(env.client(), filename, data)
    body = assert_error_page(resp, 500)
    assert "boom" not in body and "hunter2" not in body and "victim" not in body
    assert "upload was not kept" in body
    assert "secret_notes" not in body
    assert not files_under(env.tmp_root), "work directory not cleaned up on the failure path"
    assert not files_under(env.out), "an output was published for a failed request"


def test_error_id_is_in_the_response_and_in_the_log_with_the_traceback(env, monkeypatch, caplog):
    stub_failure(monkeypatch, "process_image")
    with caplog.at_level(logging.ERROR):
        resp = upload(env.client(), "photo.png", b"\x89PNG stub")
    body = assert_error_page(resp, 500)
    match = ERROR_ID.search(body)
    assert match, "no 8-hex error id in the response"
    error_id = match.group(1)
    logged = [r for r in caplog.records if error_id in r.getMessage()]
    assert logged, f"error id {error_id} not found in any log record"
    record = logged[0]
    assert record.levelno >= logging.ERROR
    message = record.getMessage()
    assert "Traceback (most recent call last)" in message, "full traceback was not logged"
    assert "RuntimeError" in message and "boom" in message  # the detail lives in the log, not in the page
    assert message.count(error_id) == 1


def test_error_ids_are_unique_per_failure(env, monkeypatch):
    stub_failure(monkeypatch, "process_image")
    ids = {ERROR_ID.search(upload(env.client(), "p.png", b"x").get_data(as_text=True)).group(1) for _ in range(5)}
    assert len(ids) == 5


def test_real_corrupt_pdf_is_an_error_not_a_success_page(env, caplog):
    with caplog.at_level(logging.ERROR):
        resp = upload(env.client(), "leaky_name.pdf", b"this is not a pdf")
    body = assert_error_page(resp, 500)
    assert "leaky_name" not in body and "not a pdf" not in body
    assert ERROR_ID.search(body)


@pytest.mark.parametrize("name", ["leaky_name.pdf", "数据.png", "');alert(1);x.docx"])
def test_error_page_does_not_echo_the_uploaded_filename(env, name):
    body = upload(env.client(), name, b"garbage").get_data(as_text=True)
    assert "leaky_name" not in body and "数据" not in body and "alert(1)" not in body


def test_a_held_open_upload_does_not_survive_the_failure_path(env, monkeypatch):
    """A failed PDF parse can leave the file open; Windows then refuses the first delete.
    The cleanup must retry, and a log handler holding the traceback must not block it."""
    import app as app_module

    real_rmtree, calls = app_module.shutil.rmtree, []

    def flaky_rmtree(path, *args, **kwargs):
        calls.append(path)
        if len(calls) == 1:
            return  # first attempt "fails" silently, as ignore_errors=True would
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(app_module.shutil, "rmtree", flaky_rmtree)
    upload(env.client(), "report.pdf", b"this is not a pdf")
    assert len(calls) >= 2, "cleanup was not retried"
    assert not files_under(env.tmp_root)


def test_failed_cleanup_is_logged_without_failing_the_request(env, monkeypatch, caplog):
    import app as app_module

    monkeypatch.setattr(app_module.shutil, "rmtree", lambda *a, **k: None)  # nothing can be deleted
    with caplog.at_level(logging.WARNING):
        resp = upload(env.client(), "notes.txt", b"note x\n")
    assert resp.status_code == 200
    assert "Could not remove work directory" in caplog.text


# ------------------------------------------------ 400: bad input

@pytest.mark.parametrize("name", ["malware.exe", "noextension", ".txt", "leaky_name.exe", "report.txt.exe"])
def test_unsupported_upload_is_a_400_error_page(env, name):
    resp = upload(env.client(), name, b"payload")
    body = assert_error_page(resp, 400)
    assert "leaky_name" not in body and "malware" not in body
    assert "unsupported" in body.lower()


# ------------------------------------------------ 413: too large

def test_oversized_upload_hits_the_error_template_not_the_werkzeug_default(env, monkeypatch):
    monkeypatch.setitem(env.app.config, "MAX_CONTENT_LENGTH", 2048)
    resp = upload(env.client(), "big.txt", b"x" * 10_000)
    body = assert_error_page(resp, 413)
    assert "Request Entity Too Large" not in body, "Werkzeug's default 413 page was served"
    assert "too large" in body.lower()
    assert not files_under(env.tmp_root, env.out)


# ------------------------------------------------ 404 / 405 use the same page

@pytest.mark.parametrize("method,path,status", [
    ("get", "/download/" + "0" * 32, 404),
    ("get", "/download/notes.txt", 404),
    ("get", "/no/such/page", 404),
    ("get", "/upload", 405),
])
def test_other_http_errors_use_the_error_page(env, method, path, status):
    body = assert_error_page(getattr(env.client(), method)(path), status)
    assert "upload was not kept" not in body  # nothing was uploaded in these cases


# ------------------------------------------------ the success page still works

def test_successful_upload_still_renders_the_report(env):
    resp = upload(env.client(), "notes.txt", b"note keepme\npassword: hunter2\n")
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "SCAN COMPLETE" in body
    assert 'id="error-page"' not in body
