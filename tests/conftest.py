import io
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

FIXTURES = os.path.join(ROOT, "tests", "fixtures")

LINK = re.compile(r'href="(/download/[^"]+)"')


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


MODEL_FILES = [os.path.join(ROOT, "services", "addons", n) for n in ("best.onnx", "numPlateDetecModel.onnx")]


def _real_model(path):
    # A checkout without Git LFS leaves a ~130-byte text pointer instead of the model.
    return os.path.isfile(path) and os.path.getsize(path) > 4096


def pytest_configure(config):
    config.addinivalue_line("markers", "needs_models: needs the real .onnx model files (Git LFS)")


def pytest_collection_modifyitems(config, items):
    missing = [os.path.basename(p) for p in MODEL_FILES if not _real_model(p)]
    if not missing:
        return
    skip = pytest.mark.skip(reason=f"real model file(s) not available (LFS pointer or absent): {', '.join(missing)}")
    for item in items:
        if "needs_models" in item.keywords:
            item.add_marker(skip)
