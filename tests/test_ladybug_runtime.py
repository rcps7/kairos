"""Linux/macOS LadybugDB runtime extraction and graph-approval diagnostics."""

import io
import os
import tarfile
from pathlib import Path

from kairos import ladybug_bootstrap as lb


def _make_release_tar(path: Path, lib_name: str, payload: bytes = b"fake-shared-library"):
    """Mimic the Linux/macOS release tarball: versioned lib + unversioned symlinks."""
    with tarfile.open(path, "w:gz") as tf:
        for header in ("lbug.h", "lbug.hpp"):
            data = b"// header\n"
            info = tarfile.TarInfo(header)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        info = tarfile.TarInfo(lib_name)
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
        if lib_name.startswith("liblbug.so"):
            link = tarfile.TarInfo("liblbug.so")
            link.type = tarfile.SYMTYPE
            link.linkname = lib_name
            tf.addfile(link)
            link2 = tarfile.TarInfo("liblbug.so.0")
            link2.type = tarfile.SYMTYPE
            link2.linkname = lib_name
            tf.addfile(link2)
        else:
            link = tarfile.TarInfo("liblbug.dylib")
            link.type = tarfile.SYMTYPE
            link.linkname = lib_name
            tf.addfile(link)
    return path


def test_extract_skips_release_symlinks_and_keeps_regular_files(tmp_path):
    archive = _make_release_tar(tmp_path / "liblbug-linux-x86_64.tar.gz",
                                "liblbug.so.0.20.4", b"so-bytes")
    out = tmp_path / "out"
    lb._extract(archive, out)

    assert (out / "liblbug.so.0.20.4").read_bytes() == b"so-bytes"
    assert (out / "lbug.h").exists()
    # Links are intentionally not created.
    assert not (out / "liblbug.so").exists()
    assert not (out / "liblbug.so").is_symlink()
    found = lb._find_library(out, ["liblbug.so", "liblbug.so.0"])
    assert found is not None and found.name == "liblbug.so.0.20.4"


def test_find_library_supports_macos_versioned_dylib(tmp_path):
    arc = _make_release_tar(tmp_path / "liblbug-osx-x86_64.tar.gz",
                            "liblbug.0.20.4.dylib", b"dylib-bytes")
    out = tmp_path / "out"
    lb._extract(arc, out)
    found = lb._find_library(out, ["liblbug.dylib"])
    assert found is not None and found.name == "liblbug.0.20.4.dylib"


def test_ensure_runtime_prepares_linux_versioned_library(tmp_path, monkeypatch):
    archive_bytes = tmp_path / "source.tar.gz"
    _make_release_tar(archive_bytes, "liblbug.so.0.20.4", b"so-bytes")
    data = archive_bytes.read_bytes()

    monkeypatch.setattr(lb, "_prepared", None)
    monkeypatch.setattr(lb, "CACHE_ROOT", tmp_path / "lbug")
    monkeypatch.setattr(lb, "_asset_info",
                        lambda: ("liblbug-linux-x86_64.tar.gz", ["liblbug.so", "liblbug.so.0"]))
    monkeypatch.setattr(lb, "_ladybug_version", lambda: "0.20.4")
    monkeypatch.setattr(lb, "_download", lambda url, dest: dest.write_bytes(data))
    saved_env = {k: os.environ.get(k) for k in
                 ("LBUG_C_API_LIB_PATH", "LBUG_PYTHON_BACKEND", "PATH")}

    try:
        info = lb.ensure_runtime(force=True)
        assert info["available"] is True, info.get("error")
        lib_path = Path(info["lib_path"])
        assert lib_path.name == "liblbug.so"
        assert lib_path.read_bytes() == b"so-bytes"
    finally:
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_approve_failure_is_not_silent_and_does_not_mark_approved():
    from kairos.main import KairosEngine

    class _Pending:
        def __init__(self):
            self.marked = []

        def get(self, pid):
            return {"id": pid, "status": "pending",
                    "payload": {"entities": [{"name": "Ada", "kind": "person"}]}}

        def mark(self, pid, status):
            self.marked.append((pid, status))
            return True

    eng = KairosEngine.__new__(KairosEngine)
    eng.config = {"graph_memory": {"enabled": False}}
    eng.graph = None
    eng.pending = _Pending()
    errors = []
    eng.record_error = lambda where, err=None: errors.append((where, err))

    assert eng.approve_pending_graph("p1") is False
    assert eng.pending.marked == []
    assert errors and errors[0][0] == "graph.store"


def test_approve_success_marks_approved():
    from types import SimpleNamespace

    from kairos.main import KairosEngine

    class _Pending:
        def __init__(self):
            self.marked = []

        def get(self, pid):
            return {"id": pid, "status": "pending",
                    "payload": {"entities": [{"name": "Ada", "kind": "person"}],
                                "relations": [], "memory": None}}

        def mark(self, pid, status):
            self.marked.append((pid, status))
            return True

    calls = []
    eng = KairosEngine.__new__(KairosEngine)
    eng.config = {"graph_memory": {"enabled": True}}
    eng.graph = SimpleNamespace(available=True,
                                upsert=lambda *a, **k: calls.append(a) or {"ok": True})
    eng.pending = _Pending()
    eng.record_error = lambda *a, **k: None

    assert eng.approve_pending_graph("p2") is True
    assert calls and eng.pending.marked == [("p2", "approved")]


def test_pending_dialog_reports_graph_failure(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import pytest
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from kairos.gui import dialogs

    class _Engine:
        def list_pending_graph(self):
            return [{"id": "p1", "source": "chat",
                     "payload": {"entities": [{"name": "Ada"}], "relations": []}}]

        def get_pending_graph(self, pid):
            return {"id": pid, "status": "pending",
                    "payload": {"entities": [{"name": "Ada"}], "relations": []}}

        def update_pending_graph(self, pid, payload):
            return True

        def approve_pending_graph(self, pid):
            return False

        def reject_pending_graph(self, pid):
            return True

        def graph_stats(self):
            return {"available": False, "error": "runtime extraction failed"}

    app = QApplication.instance() or QApplication([])
    warnings = []
    monkeypatch.setattr(dialogs.QMessageBox, "warning",
                        lambda *args, **kwargs: warnings.append(args))
    dlg = dialogs.PendingDialog(_Engine())
    dlg.list.setCurrentRow(0)
    dlg._approve()
    assert warnings
    assert "runtime extraction failed" in " ".join(str(a) for a in warnings[0])
    dlg.deleteLater()
    app.processEvents()
