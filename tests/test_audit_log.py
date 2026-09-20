"""Audit log: one JSON line per run, and never any document content or the filename (C8)."""
import json

from conftest import upload

SECRETS = ["ZQXV-secret-9917", "quartz.marmot@example.com", "ABCDE1234F", "9876543210", "confidential_dossier_name"]


def test_record_emitted_and_leaks_nothing(env, monkeypatch, tmp_path):
    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv("REDACTOR_AUDIT_LOG", str(log))
    body = "\n".join(f"line {i}: {s}" for i, s in enumerate(SECRETS)).encode()
    resp = upload(env.client(), "confidential_dossier_name.txt", body)
    assert resp.status_code == 200

    raw = log.read_text()
    records = [json.loads(line) for line in raw.splitlines()]
    assert len(records) == 1
    r = records[0]
    assert r["success"] is True and r["error_id"] is None
    assert r["file_extension"] == ".txt" and r["file_size_bytes"] == len(body)
    assert len(r["run_id"]) == 32 and r["timestamp"].endswith("Z")
    assert set(r["stage_durations_ms"]) == {"save", "redact", "publish"}
    for secret in SECRETS:
        assert secret not in raw


def test_failed_run_logs_failure_with_matching_error_id(env, monkeypatch, tmp_path):
    import app as app_module

    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv("REDACTOR_AUDIT_LOG", str(log))

    def boom(_text):
        raise RuntimeError("boom " + SECRETS[0])

    monkeypatch.setattr(app_module, "redact_text", boom)
    resp = upload(env.client(), "notes.txt", b"hello")
    assert resp.status_code == 500

    raw = log.read_text()
    (r,) = [json.loads(line) for line in raw.splitlines()]
    assert r["success"] is False and r["run_id"] is None
    assert r["error_id"] and r["error_id"] in resp.get_data(as_text=True)
    assert SECRETS[0] not in raw
