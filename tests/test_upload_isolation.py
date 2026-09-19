"""Regression tests for AUDIT.md C1 (txt download was the original), C2 (uploads kept in
static/) and C3 (uploads with the same name collided), plus the filename edge cases (S2).

Everything runs through Flask's test client against a per-test temp area:
  cwd/static/uploads  exists but must stay empty
  tmp_root            stands in for the system temp dir (tempfile.tempdir)
  out                 the app's OUTPUT_FOLDER
"""
import io
import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import fitz
import numpy as np
import pytest
from docx import Document

from conftest import FIXTURES

LINK = re.compile(r'href="(/download/[^"]+)"')
ROUNDS = 10


@pytest.fixture
def env(tmp_path, monkeypatch):
    import tempfile

    cwd, tmp_root, out = tmp_path / "cwd", tmp_path / "tmp", tmp_path / "out"
    for d in (cwd, tmp_root):
        d.mkdir()
    (cwd / "static" / "uploads").mkdir(parents=True)  # what a deployed instance already has
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_root))
    import app as app_module

    monkeypatch.setitem(app_module.app.config, "TESTING", True)
    monkeypatch.setitem(app_module.app.config, "OUTPUT_FOLDER", str(out))
    monkeypatch.setitem(app_module.app.config, "OUTPUT_TTL_SECONDS", 900)
    return SimpleNamespace(
        app=app_module.app, cwd=cwd, tmp_root=tmp_root, out=out, tmp_path=tmp_path,
        client=app_module.app.test_client,
    )


def upload(client, name, data, **form):
    return client.post(
        "/upload",
        data={"file": (io.BytesIO(data), name), **form},
        content_type="multipart/form-data",
    )


def link_of(resp):
    links = LINK.findall(resp.get_data(as_text=True))
    assert len(links) == 1, f"expected exactly one download link, got {links} (status {resp.status_code})"
    return links[0]


def files_under(*roots):
    return sorted(p for root in roots for p in Path(root).rglob("*") if p.is_file())


def png(color_bgr):
    ok, buf = cv2.imencode(".png", np.full((120, 160, 3), color_bgr, np.uint8))
    assert ok
    return buf.tobytes()


def center_bgr(data):
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return tuple(int(v) for v in img[img.shape[0] // 2, img.shape[1] // 2])


# ---------------------------------------------------------------- C3: real concurrency

TXT_A = b"note alpha AAAA\npassword: secretA\n"
TXT_B = b"note bravo BBBB\npassword: secretB\n"
RED, GREEN = (0, 0, 255), (0, 255, 0)


def simultaneous(env, jobs, download_in_thread):
    """Run every job (name, bytes) at the same instant, one thread and one client each.

    Returns {index: (response, downloaded_bytes)}. A barrier releases all threads together
    so the requests genuinely overlap; sequential requests would not be a race.
    """
    barrier = threading.Barrier(len(jobs))
    results, errors = {}, []

    def worker(i, name, data):
        try:
            client = env.client()
            barrier.wait(timeout=10)
            resp = upload(client, name, data)
            got = client.get(link_of(resp)).data if download_in_thread else None
            results[i] = (resp, got, client)
        except Exception as exc:  # surfaced below; a thread must never fail silently
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker, args=(i, *job)) for i, job in enumerate(jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors
    assert len(results) == len(jobs), "a worker thread did not finish"
    return results


@pytest.mark.parametrize("download_in_thread", [False, True], ids=["download-after-both", "download-inside-thread"])
def test_race_same_filename_txt_each_download_returns_its_own_content(env, download_in_thread):
    for round_no in range(ROUNDS):
        res = simultaneous(env, [("scan.txt", TXT_A), ("scan.txt", TXT_B)], download_in_thread)
        links = {i: link_of(res[i][0]) for i in res}
        got = {i: res[i][2].get(links[i]).data for i in res}
        assert b"AAAA" in got[0] and b"BBBB" not in got[0], f"user A received: {got[0]!r}"
        assert b"BBBB" in got[1] and b"AAAA" not in got[1], f"user B received: {got[1]!r}"
        assert b"secretA" not in got[0] + got[1] and b"secretB" not in got[0] + got[1]
        assert links[0] != links[1], "both uploads were handed the same download URL"
        assert len(files_under(env.out)) == 2 * (round_no + 1)  # exactly one output per upload
    assert not files_under(env.tmp_root), "work files left behind after the requests"
    assert not files_under(env.cwd), "files written into the working tree"


@pytest.mark.parametrize("download_in_thread", [False, True], ids=["download-after-both", "download-inside-thread"])
def test_race_same_filename_png_each_download_returns_its_own_image(env, download_in_thread):
    for _ in range(ROUNDS):
        res = simultaneous(env, [("scan.png", png(RED)), ("scan.png", png(GREEN))], download_in_thread)
        got = {i: res[i][2].get(link_of(res[i][0])).data for i in res}
        assert center_bgr(got[0]) == RED
        assert center_bgr(got[1]) == GREEN
    assert not files_under(env.tmp_root)
    assert not files_under(env.cwd)


def test_race_many_users_same_filename(env):
    jobs = [("scan.txt", f"note user{n:02d} MARK{n:02d}\n".encode()) for n in range(8)]
    res = simultaneous(env, jobs, download_in_thread=True)
    for i in range(8):
        body = res[i][1]
        assert f"MARK{i:02d}".encode() in body
        assert sum(b"MARK" in line.encode() for line in body.decode().splitlines()) == 1
    assert len({link_of(res[i][0]) for i in res}) == 8
    assert len(files_under(env.out)) == 8


# ---------------------------------------------------------------- C2: nothing kept, nothing public

def test_original_upload_is_not_kept_anywhere(env):
    r = upload(env.client(), "notes.txt", b"note keepme\npassword: hunter2\n")
    assert r.status_code == 200
    for path in files_under(env.cwd, env.tmp_root, env.out):
        assert b"hunter2" not in path.read_bytes(), f"original content persisted in {path}"
    assert not files_under(env.tmp_root), "work directory not cleaned up"
    assert not files_under(env.cwd), "something was written into the working tree / static/uploads"
    assert len(files_under(env.out)) == 1, "only the final output may remain"


def test_static_uploads_is_not_a_download_route(env):
    upload(env.client(), "notes.txt", b"note keepme\n")
    assert env.client().get("/static/uploads/notes.txt").status_code == 404


def test_error_path_leaves_no_files(env):
    upload(env.client(), "broken.pdf", b"this is not a pdf")
    assert not files_under(env.tmp_root), "work directory not cleaned up after an error"
    assert not files_under(env.out), "an output was published for a failed request"
    assert not files_under(env.cwd)


def test_expired_outputs_are_purged_and_fresh_ones_kept(env):
    env.out.mkdir()
    old, fresh = env.out / ("a" * 32 + ".txt"), env.out / ("b" * 32 + ".txt")
    old.write_text("old")
    fresh.write_text("fresh")
    long_ago = time.time() - 3600
    os.utime(old, (long_ago, long_ago))
    env.app.config["OUTPUT_TTL_SECONDS"] = 60
    upload(env.client(), "n.txt", b"note x\n")
    assert not old.exists()
    assert fresh.exists()


# ---------------------------------------------------------------- C1: every format serves redacted output

def test_txt_download_is_redacted_not_the_original(env):
    original = b"note keepme\nname: Alice Smith\npassword: hunter2\n"
    c = env.client()
    body = c.get(link_of(upload(c, "notes.txt", original))).data
    assert body != original
    assert b"hunter2" not in body and b"Alice" not in body
    assert b"[REDACTED]" in body and b"keepme" in body


def test_docx_download_is_redacted(env):
    doc = Document()
    doc.add_paragraph("note keepme")
    doc.add_paragraph("Password: hunter2")
    buf = io.BytesIO()
    doc.save(buf)
    c = env.client()
    body = c.get(link_of(upload(c, "report.docx", buf.getvalue()))).data
    text = "\n".join(p.text for p in Document(io.BytesIO(body)).paragraphs)
    assert "hunter2" not in text and "[REDACTED]" in text and "keepme" in text


def test_pdf_download_is_redacted(env):
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "note keepme\npassword: hunter2", fontsize=11)
    c = env.client()
    body = c.get(link_of(upload(c, "report.pdf", pdf.tobytes()))).data
    assert body.startswith(b"%PDF")
    text = "".join(page.get_text() for page in fitz.open(stream=body, filetype="pdf"))
    assert "hunter2" not in text and "[REDACTED]" in text and "keepme" in text


def test_other_format_download_is_redacted(env, monkeypatch):
    import services.others as others

    monkeypatch.setattr(others.pypandoc, "convert_file", lambda *a, **k: "note keepme\npassword: hunter2\n")
    c = env.client()
    body = c.get(link_of(upload(c, "readme.md", b"# ignored, pandoc is stubbed"))).data
    assert b"hunter2" not in body and b"[REDACTED]" in body and b"keepme" in body


def test_image_download_is_redacted_not_the_original(env):
    original = (Path(FIXTURES) / "images" / "img-122.jpg").read_bytes()
    c = env.client()
    resp = upload(c, "signed.jpg", original, redact_signature="on")
    assert "1" in re.sub(r"\D", "", resp.get_data(as_text=True))  # page rendered
    body = c.get(link_of(resp)).data
    assert body != original
    before = cv2.imdecode(np.frombuffer(original, np.uint8), cv2.IMREAD_COLOR)
    after = cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR)
    assert before.shape == after.shape
    assert not np.array_equal(before, after), "the detected signature region is unchanged"


# ---------------------------------------------------------------- download route

def test_download_id_is_a_uuid_unrelated_to_the_uploaded_name(env):
    c = env.client()
    resp = c.get(link_of(upload(c, "quarterly_report_2026.txt", b"note keepme\n")))
    link = link_of(upload(c, "quarterly_report_2026.txt", b"note keepme\n"))
    assert re.fullmatch(r"/download/[0-9a-f]{32}", link), link
    assert "quarterly" not in link
    assert "quarterly" not in resp.headers.get("Content-Disposition", "")
    assert [p.name for p in files_under(env.out)] and all("quarterly" not in p.name for p in files_under(env.out))


@pytest.mark.parametrize("path", [
    "notes.txt", "secret", "0" * 32, "A" * 32, "0" * 31, "0" * 33, "../app.py", "%2e%2e%2fapp.py",
    "..%5capp.py", "0" * 32 + ".txt", "0" * 32 + ".py",
])
def test_download_rejects_anything_that_is_not_a_known_output(env, path):
    env.out.mkdir()
    (env.out / "secret.txt").write_text("planted, not an app output")
    (env.out / ("c" * 32 + ".py")).write_text("planted with a disallowed extension")
    assert env.client().get(f"/download/{path}").status_code == 404


def test_download_rejects_planted_files_with_bad_names_or_extensions(env):
    env.out.mkdir()
    (env.out / "secret.txt").write_text("planted")
    (env.out / ("c" * 32 + ".py")).write_text("planted")
    c = env.client()
    assert c.get("/download/secret").status_code == 404
    assert c.get("/download/" + "c" * 32).status_code == 404


# ---------------------------------------------------------------- extension allowlist before saving

@pytest.mark.parametrize("name", ["malware.exe", "noextension", ".txt", "report.txt.exe", "script.php", "a.svg", "x.txt."])
def test_disallowed_extension_is_rejected_before_anything_is_written(env, monkeypatch, name):
    from werkzeug.datastructures import FileStorage

    def must_not_save(self, *a, **k):
        raise AssertionError("upload was written to disk before the extension check")

    monkeypatch.setattr(FileStorage, "save", must_not_save)
    resp = upload(env.client(), name, b"payload")
    assert resp.status_code == 400
    assert not files_under(env.tmp_root, env.cwd, env.out)
    assert not list(env.tmp_root.iterdir()), "a work directory was created for a rejected upload"


# ---------------------------------------------------------------- S7 filename / encoding edge cases

@pytest.mark.parametrize("name", [
    "数据.txt", "???.txt", "../../etc/passwd.txt", "a b (1).TXT", "C:\\evil\\x.txt", "über.txt", "x" * 400 + ".txt",
])
def test_odd_filenames_still_work_and_take_the_extension_from_the_original(env, name):
    c = env.client()
    resp = upload(c, name, b"note keepme\npassword: hunter2\n")
    assert resp.status_code == 200, name
    body = c.get(link_of(resp)).data
    assert b"keepme" in body and b"hunter2" not in body
    assert not files_under(env.tmp_root, env.cwd)


def test_displayed_name_cannot_break_out_of_the_javascript_string(env):
    page = upload(env.client(), "a');alert(1);('.txt", b"note x\n").get_data(as_text=True)
    assert "showFileDetails('" in page, "result page did not render"
    handler = page.split("showFileDetails('", 1)[1].split("')", 1)[0]
    assert "'" not in handler and "(" not in handler and ";" not in handler, handler
    assert "alert(1)" not in page


@pytest.mark.parametrize("label,data", [
    ("latin-1", "note caf\xe9 ok\npassword: hunter2\n".encode("latin-1")),
    ("utf-8-bom", b"\xef\xbb\xbf" + "note café ok\npassword: hunter2\n".encode()),
    ("utf-16", "note café ok\npassword: hunter2\n".encode("utf-16")),
    ("garbage", b"note ok \xff\xfe\x80\x81 \npassword: hunter2\n"),
])
def test_non_utf8_txt_is_handled_and_output_is_utf8(env, label, data):
    c = env.client()
    resp = upload(c, "legacy.txt", data)
    assert resp.status_code == 200, label
    text = c.get(link_of(resp)).data.decode("utf-8")  # must be valid UTF-8
    assert "hunter2" not in text and "[REDACTED]" in text and "ok" in text
    if label != "garbage":
        assert "café" in text
