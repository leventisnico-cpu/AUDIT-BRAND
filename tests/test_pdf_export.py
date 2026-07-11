"""PDF export — both paths (soffice present/absent) covered deterministically.

The real conversion depends on whether LibreOffice is installed on the host,
which made coverage of this module environment-dependent. These tests stub the
binary lookup and subprocess so every branch runs everywhere.
"""

import os
import shutil
import subprocess
import types

import pytest

from fleetvault.report import pdf_export


def test_soffice_bin_found(monkeypatch):
    monkeypatch.setattr(shutil, "which",
                        lambda name: "/usr/bin/soffice" if name == "soffice" else None)
    assert pdf_export._soffice_bin() == "/usr/bin/soffice"


def test_soffice_bin_missing(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert pdf_export._soffice_bin() is None


def test_docx_to_pdf_requires_soffice(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_export, "_soffice_bin", lambda: None)
    with pytest.raises(RuntimeError, match="not found on PATH"):
        pdf_export.docx_to_pdf(str(tmp_path / "a.docx"), str(tmp_path / "a.pdf"))


def _fake_run(create_pdf, returncode=0):
    def run(cmd, capture_output=True, text=True, timeout=None):
        if create_pdf:
            out_dir = cmd[cmd.index("--outdir") + 1]
            docx = cmd[-1]
            name = os.path.splitext(os.path.basename(docx))[0] + ".pdf"
            with open(os.path.join(out_dir, name), "wb") as fh:
                fh.write(b"%PDF-1.4 fake")
        return types.SimpleNamespace(returncode=returncode, stdout="", stderr="boom")
    return run


def test_docx_to_pdf_converts_and_renames(monkeypatch, tmp_path):
    docx = tmp_path / "Margin-Leak-Audit.docx"
    docx.write_bytes(b"docx")
    target = tmp_path / "out" / "custom-name.pdf"
    monkeypatch.setattr(pdf_export, "_soffice_bin", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(subprocess, "run", _fake_run(create_pdf=True))
    result = pdf_export.docx_to_pdf(str(docx), str(target))
    # soffice writes <docx-stem>.pdf; the export must deliver the requested name
    assert result == str(target)
    assert target.is_file()
    assert not (tmp_path / "out" / "Margin-Leak-Audit.pdf").exists()


def test_docx_to_pdf_surfaces_soffice_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_export, "_soffice_bin", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(subprocess, "run", _fake_run(create_pdf=False, returncode=1))
    with pytest.raises(RuntimeError, match="conversion failed"):
        pdf_export.docx_to_pdf(str(tmp_path / "a.docx"), str(tmp_path / "a.pdf"))


def test_docx_to_pdf_detects_missing_output(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_export, "_soffice_bin", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(subprocess, "run", _fake_run(create_pdf=False, returncode=0))
    with pytest.raises(RuntimeError, match="no output file"):
        pdf_export.docx_to_pdf(str(tmp_path / "a.docx"), str(tmp_path / "a.pdf"))
