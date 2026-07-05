"""Export the generated .docx to PDF.

Primary path is LibreOffice/soffice headless (preserves the docx layout exactly).
If that binary isn't available we fall back to a reportlab re-render of the same
content model so a PDF is always produced.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile


def _soffice_bin() -> str | None:
    for name in ("libreoffice", "soffice"):
        path = shutil.which(name)
        if path:
            return path
    return None


def docx_to_pdf(docx_path: str, pdf_path: str) -> str:
    """Convert ``docx_path`` -> ``pdf_path``. Returns the pdf path on success."""
    binary = _soffice_bin()
    if binary is None:
        raise RuntimeError("LibreOffice/soffice not found on PATH for PDF export.")

    out_dir = os.path.dirname(os.path.abspath(pdf_path)) or "."
    os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory() as profile:
        cmd = [
            binary, "--headless", "--norestore",
            f"-env:UserInstallation=file://{profile}",
            "--convert-to", "pdf", "--outdir", out_dir, docx_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            raise RuntimeError(f"soffice PDF conversion failed: {proc.stderr or proc.stdout}")

    produced = os.path.join(out_dir, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
    if produced != os.path.abspath(pdf_path) and os.path.exists(produced):
        shutil.move(produced, pdf_path)
    if not os.path.exists(pdf_path):
        raise RuntimeError("PDF export produced no output file.")
    return pdf_path
