import io
import stat
import zipfile

import pytest

from idlegrid.common.models import JobManifest
from idlegrid.packager import bundle
from idlegrid.packager.bundle import BundleRejected, JobUnpackager


def make_zip(files: dict, manifest=True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        if manifest:
            z.writestr("manifest.json", JobManifest(job_name="j", entrypoint="a.py").model_dump_json())
        for name, content in files.items():
            z.writestr(name, content)
    return buffer.getvalue()


def link(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"not a zip", "not a zip"),
        (make_zip({"a.py": ""}, manifest=False), "no manifest"),
        (make_zip({"b.py": ""}), "does not contain"),
        (make_zip({"a.py": "", "../evil.py": ""}), "traversal"),
        (make_zip({"a.py": "", "/etc/evil": ""}), "traversal"),
        (make_zip({"a.py": "", link("shortcut"): "/etc/passwd"}), "link"),
    ],
)
def test_bad_bundles_are_refused_and_unpack_nothing(tmp_path, data, message):
    target = tmp_path / "workspace"
    with pytest.raises(BundleRejected, match=message):
        JobUnpackager.extract_bundle(data, target)
    assert not target.exists() and not (tmp_path / "evil.py").exists()


def test_size_and_count_limits(tmp_path, monkeypatch):
    data = make_zip({"a.py": "x" * 1000, "b.py": ""})
    for name, limit in (("MAX_FILES", 2), ("MAX_UNPACKED_BYTES", 500), ("MAX_BUNDLE_BYTES", 100)):
        with monkeypatch.context() as m:
            m.setattr(bundle, name, limit)
            with pytest.raises(BundleRejected):
                JobUnpackager.extract_bundle(data, tmp_path / "w")
    assert JobUnpackager.extract_bundle(data, tmp_path / "w").entrypoint == "a.py"
