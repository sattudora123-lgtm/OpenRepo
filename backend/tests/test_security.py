import io
import zipfile
import pytest
from pathlib import Path
from app.engine.ingestion import extract_zip_securely, SecurityException

def test_zip_slip_traversal_prevention(tmp_path):
    # Create malicious zip with ../../../evil.txt
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../evil.txt", "malicious payload")
    buf.seek(0)

    target_dir = tmp_path / "sandbox"
    with pytest.raises(SecurityException) as excinfo:
        extract_zip_securely(buf.getvalue(), target_dir)
    assert "traversal" in str(excinfo.value).lower()

def test_safe_extraction(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("src/index.ts", "console.log('safe');")
        zf.writestr("README.md", "# Test Project")
    buf.seek(0)

    target_dir = tmp_path / "safe_sandbox"
    extracted = extract_zip_securely(buf.getvalue(), target_dir)
    assert (extracted / "src" / "index.ts").exists()
    assert (extracted / "README.md").exists()
