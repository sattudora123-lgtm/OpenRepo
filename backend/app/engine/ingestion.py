import os
import zipfile
import shutil
import tempfile
import re
from pathlib import Path
from app.config import settings

class SecurityException(Exception):
    pass

IGNORE_DIRS = {
    ".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv", "env",
    ".next", "dist", "build", "out", ".cache", ".pytest_cache", ".ruff_cache",
    ".idea", ".vscode", "coverage", ".turbo", ".yarn"
}

IGNORE_EXTENSIONS = {
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".dylib", ".exe", ".bin",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg",
    ".mp4", ".mp3", ".wav", ".zip", ".tar", ".gz", ".7z", ".rar",
    ".woff", ".woff2", ".ttf", ".eot", ".pdf", ".lock"
}

def is_safe_path(base_dir: Path, target_path: Path) -> bool:
    try:
        resolved_base = base_dir.resolve()
        resolved_target = target_path.resolve()
        return resolved_base in resolved_target.parents or resolved_base == resolved_target
    except Exception:
        return False

def extract_zip_securely(zip_bytes_or_path: bytes | Path, target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    
    # If bytes, write to temporary file
    temp_zip_file = None
    if isinstance(zip_bytes_or_path, bytes):
        if len(zip_bytes_or_path) > settings.MAX_UPLOAD_SIZE_BYTES:
            raise SecurityException(f"Uploaded zip exceeds maximum size of {settings.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)}MB.")
        temp_zip_file = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
        temp_zip_file.write(zip_bytes_or_path)
        temp_zip_file.close()
        zip_path = Path(temp_zip_file.name)
    else:
        zip_path = zip_bytes_or_path

    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            total_uncompressed_size = 0
            file_count = 0
            infolist = zf.infolist()

            if len(infolist) > settings.MAX_FILE_COUNT:
                raise SecurityException(f"Zip contains {len(infolist)} files, exceeding limit of {settings.MAX_FILE_COUNT}.")

            for info in infolist:
                file_count += 1
                total_uncompressed_size += info.file_size
                
                # Check decompression bomb limits
                if total_uncompressed_size > settings.MAX_EXTRACTED_SIZE_BYTES:
                    raise SecurityException(f"Uncompressed repository size exceeds {settings.MAX_EXTRACTED_SIZE_BYTES // (1024 * 1024)}MB.")
                
                if info.file_size > settings.MAX_SINGLE_FILE_BYTES:
                    raise SecurityException(f"Single file '{info.filename}' exceeds limit of {settings.MAX_SINGLE_FILE_BYTES // (1024 * 1024)}MB.")

                # Zip Slip / Path Traversal Check
                filename = info.filename.replace('\\', '/')
                if filename.startswith('/') or '..' in filename.split('/'):
                    raise SecurityException(f"Dangerous path traversal detected in zip archive: '{info.filename}'.")

                dest_path = target_dir / filename
                if not is_safe_path(target_dir, dest_path):
                    raise SecurityException(f"Zip member extracts outside destination: '{info.filename}'.")

            # Safe extraction
            for info in infolist:
                filename = info.filename.replace('\\', '/')
                parts = [p for p in filename.split('/') if p]
                if not parts:
                    continue

                # Skip ignored directory trees during extraction
                if any(p in IGNORE_DIRS for p in parts):
                    continue

                dest_path = target_dir / Path(*parts)
                if info.is_dir():
                    dest_path.mkdir(parents=True, exist_ok=True)
                else:
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(dest_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)

        # Flatten if single root directory was extracted (common with GitHub zip archives)
        entries = [e for e in target_dir.iterdir() if e.name not in IGNORE_DIRS]
        if len(entries) == 1 and entries[0].is_dir():
            single_dir = entries[0]
            temp_move_dir = target_dir.parent / f"{target_dir.name}_temp_move"
            shutil.move(str(single_dir), str(temp_move_dir))
            for item in temp_move_dir.iterdir():
                shutil.move(str(item), str(target_dir / item.name))
            shutil.rmtree(str(temp_move_dir), ignore_errors=True)

        return target_dir
    finally:
        if temp_zip_file and os.path.exists(temp_zip_file.name):
            try:
                os.unlink(temp_zip_file.name)
            except Exception:
                pass

async def download_github_repository(github_url: str, target_dir: Path) -> Path:
    import httpx
    # Sanitize and parse GitHub URL
    match = re.search(r"github\.com/([^/]+)/([^/]+?)(?:\.git|/)?$", github_url.strip())
    if not match:
        raise ValueError("Invalid GitHub URL. Expected format: https://github.com/owner/repository")
    
    owner, repo = match.group(1), match.group(2)
    # Prefer main branch, fallback to master
    branches = ["main", "master"]
    zip_bytes = None
    
    async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as client:
        for branch in branches:
            archive_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.zip"
            resp = await client.get(archive_url)
            if resp.status_code == 200:
                zip_bytes = resp.content
                break

    if not zip_bytes:
        raise ValueError(f"Could not download repository '{owner}/{repo}'. Please check repository name and visibility.")

    return extract_zip_securely(zip_bytes, target_dir)
