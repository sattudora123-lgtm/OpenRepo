import uuid
import shutil
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks
from sqlalchemy.orm import Session

from app.config import REPOS_DIR
from app.database import get_db
from app.models import Repository, Analysis
from app.schemas.repository import RepositoryResponse, RepositoryDetail, RepositoryCreateGitHub
from app.engine.ingestion import extract_zip_securely, download_github_repository, SecurityException
from app.engine.orchestrator import run_repository_analysis

router = APIRouter(prefix="/repositories", tags=["Repositories"])


def _latest_analysis(db: Session, repo_id: str) -> Analysis | None:
    return (
        db.query(Analysis)
        .filter(Analysis.repository_id == repo_id)
        .order_by(Analysis.created_at.desc())
        .first()
    )


def _to_response(repo: Repository, latest: Analysis | None) -> RepositoryResponse:
    return RepositoryResponse(
        id=repo.id,
        name=repo.name,
        description=repo.description,
        source_type=repo.source_type,
        github_url=repo.github_url,
        status=repo.status,
        error_message=repo.error_message,
        created_at=repo.created_at,
        updated_at=repo.updated_at,
        latest_analysis_id=latest.id if latest else None,
        metrics_summary=latest.metrics if latest else None,
    )


@router.post("/upload-zip", response_model=RepositoryResponse)
async def upload_zip_repository(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    name: str | None = Form(None),
    description: str | None = Form(None),
    db: Session = Depends(get_db),
):
    if not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip archive files are accepted.")

    repo_id = str(uuid.uuid4())
    repo_name = name or Path(file.filename).stem or "Uploaded Repository"
    target_dir = REPOS_DIR / repo_id

    try:
        content = await file.read()
        extract_zip_securely(content, target_dir)
    except SecurityException as se:
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Security violation during upload: {str(se)}")
    except Exception as e:
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Failed to extract repository: {str(e)}")

    repo = Repository(
        id=repo_id,
        name=repo_name,
        description=description,
        source_type="zip",
        extracted_path=str(target_dir),
        status="pending",
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)

    # Run analysis immediately so the workspace opens with a complete graph.
    try:
        run_repository_analysis(repo.id, db)
    except Exception:
        # Status has already been updated to failed in the orchestrator.
        pass

    db.refresh(repo)
    latest = _latest_analysis(db, repo.id)
    return _to_response(repo, latest)


@router.post("/connect-github", response_model=RepositoryResponse)
async def connect_github_repository(
    payload: RepositoryCreateGitHub,
    db: Session = Depends(get_db),
):
    repo_id = str(uuid.uuid4())
    target_dir = REPOS_DIR / repo_id

    try:
        await download_github_repository(payload.github_url, target_dir)
    except Exception as e:
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"GitHub connection failed: {str(e)}")

    repo_name = payload.name or payload.github_url.split("/")[-1].replace(".git", "")
    repo = Repository(
        id=repo_id,
        name=repo_name,
        description=payload.description or f"Imported from {payload.github_url}",
        source_type="github",
        github_url=payload.github_url,
        extracted_path=str(target_dir),
        status="pending",
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)

    try:
        run_repository_analysis(repo.id, db)
    except Exception:
        pass

    db.refresh(repo)
    latest = _latest_analysis(db, repo.id)
    return _to_response(repo, latest)


@router.get("", response_model=list[RepositoryResponse])
def list_repositories(db: Session = Depends(get_db)):
    repositories = db.query(Repository).order_by(Repository.updated_at.desc()).all()
    return [_to_response(repo, _latest_analysis(db, repo.id)) for repo in repositories]


@router.get("/{repo_id}", response_model=RepositoryDetail)
def get_repository(repo_id: str, db: Session = Depends(get_db)):
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")

    latest = _latest_analysis(db, repo.id)
    return RepositoryDetail(
        id=repo.id,
        name=repo.name,
        description=repo.description,
        source_type=repo.source_type,
        github_url=repo.github_url,
        status=repo.status,
        error_message=repo.error_message,
        created_at=repo.created_at,
        updated_at=repo.updated_at,
        latest_analysis_id=latest.id if latest else None,
        metrics_summary=latest.metrics if latest else None,
        languages=latest.languages if latest else None,
        frameworks=latest.frameworks if latest else None,
        metrics=latest.metrics if latest else None,
        dependency_summary=latest.dependency_summary if latest else None,
    )


@router.post("/{repo_id}/reanalyze", response_model=RepositoryResponse)
def reanalyze_repository(repo_id: str, db: Session = Depends(get_db)):
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")

    try:
        run_repository_analysis(repo.id, db)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Re-analysis failed: {str(e)}")

    db.refresh(repo)
    return _to_response(repo, _latest_analysis(db, repo.id))


@router.delete("/{repo_id}")
def delete_repository(repo_id: str, db: Session = Depends(get_db)):
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")

    target_dir = Path(repo.extracted_path)
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)

    db.delete(repo)
    db.commit()
    return {"status": "deleted", "id": repo_id}
