"""Regression tests for the public-hosting audit (AUDIT.md), C7 and C8."""
import io
import os
import runpy

import pytest

from conftest import ROOT

SECRET_TEXT = b"name: Alice Smith\npassword: hunter2\nphone number: 9876543210\n"


@pytest.fixture
def client(tmp_path, monkeypatch):
    # The app resolves its upload folder against the working directory.
    monkeypatch.chdir(tmp_path)
    import app as app_module

    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def _run_main(monkeypatch, tmp_path, env):
    """Execute app.py as __main__ and return the kwargs it passed to Flask.run()."""
    import flask

    calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(flask.Flask, "run", lambda self, *a, **kw: calls.append(kw))
    for name in ("REDACTOR_DEBUG", "FLASK_DEBUG"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    runpy.run_path(os.path.join(ROOT, "app.py"), run_name="__main__")
    assert len(calls) == 1, "app.py did not call app.run() exactly once"
    return calls[0]


# ---- C7: debug mode must be off unless explicitly enabled ----

def test_debug_is_off_by_default(monkeypatch, tmp_path):
    assert not _run_main(monkeypatch, tmp_path, {}).get("debug")


def test_debug_needs_explicit_env_var(monkeypatch, tmp_path):
    assert _run_main(monkeypatch, tmp_path, {"REDACTOR_DEBUG": "1"}).get("debug") is True


@pytest.mark.parametrize("value", ["0", "", "false", "no"])
def test_debug_stays_off_for_falsy_values(monkeypatch, tmp_path, value):
    assert not _run_main(monkeypatch, tmp_path, {"REDACTOR_DEBUG": value}).get("debug")


# ---- C8: nothing from an upload may reach stdout/stderr ----

def _assert_silent(capfd, *needles):
    out, err = capfd.readouterr()
    text = out + err
    for needle in needles:
        assert needle not in text, f"{needle!r} leaked to the server log:\n{text}"


def test_text_upload_prints_no_document_content_or_filename(client, capfd):
    r = client.post(
        "/upload",
        data={"file": (io.BytesIO(SECRET_TEXT), "secret_report.txt")},
        content_type="multipart/form-data",
    )
    assert r.status_code == 200
    _assert_silent(capfd, "hunter2", "Alice", "9876543210", "secret_report")


def test_failed_upload_logs_no_filename_or_content(client, capfd):
    r = client.post(
        "/upload",
        data={"file": (io.BytesIO(b"not really a pdf"), "leaky_name.pdf")},
        content_type="multipart/form-data",
    )
    assert r.status_code in (200, 400, 500)
    _assert_silent(capfd, "leaky_name", "not really a pdf")


def test_redact_text_does_not_print_content(capfd):
    from services.txt import redact_text

    redact_text("password: hunter2")
    _assert_silent(capfd, "hunter2", "REDACTED")
